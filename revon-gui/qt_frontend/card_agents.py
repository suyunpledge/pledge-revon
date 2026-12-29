"""Per-lane cooperative control of existing Work sidecars. No process-wide pause or kill."""
import threading
import uuid


class ChildStop:
    def __init__(self,parent,role,emit):
        self.key=uuid.uuid4().hex
        self.role=role
        self.parent=parent
        self._signal=emit
        self._stop=threading.Event()
        self._run=threading.Event()
        self._run.set()
        self._lock=threading.RLock()
        self._phase='queued'
        self._round=0
        self._detail=''

    def is_set(self):
        return self._stop.is_set() or self.parent.is_set()

    def wait(self,seconds=None):
        import time
        limit=None if seconds is None else time.monotonic()+seconds
        while not self.is_set():
            if limit is not None and time.monotonic()>=limit:return False
            self._stop.wait(.05 if limit is None else max(0,min(.05,limit-time.monotonic())))
        return True

    def _notify(self):
        state='stopped' if self.is_set() and self._phase not in ('done','failed') else (
            'paused' if not self._run.is_set() else self._phase)
        self._signal(dict(uid=self.key,role=self.role,phase=state,round=self._round,detail=self._detail))

    def checkpoint(self):
        while not self._run.wait(.08):
            if self.is_set():return False
        return not self.is_set()

    def change(self,action):
        with self._lock:
            if self.is_set() or self._phase not in ('running','queued'):return False
            if action=='pause':self._run.clear()
            elif action=='resume':self._run.set()
            elif action=='stop':
                self._stop.set()
                self._run.set()
            else:return False
            self._notify()
            return True

    def execute(self,worker):
        with self._lock:
            self._phase='running'
            self._round+=1
            self._detail=''
            self._notify()
        self.checkpoint()
        # The provider transport already aborts a socket on is_set(). Never retry a stopped call.
        try: result=worker(self)
        except BaseException:
            with self._lock:
                self._phase='failed'
                self._run.set()
                self._notify()
            raise
        while True:
            self.checkpoint()
            with self._lock:
                if not self._run.is_set() and not self.is_set():continue
                if self.is_set():
                    result.output=''
                    result.error='已单独终止'
                    self._phase='stopped'
                else:self._phase='done' if result.ok else 'failed'
                self._detail=str(result.model_used or '')[:70]
                self._notify()
                return result


class TurnStop(threading.Event):
    def __init__(self,announce):
        super().__init__()
        self.announce=announce

    def lanes(self,agents):
        result=[]
        for agent in agents:
            lane=ChildStop(self,str(agent.role)[:88],lambda row:self.announce('update',row))
            self.announce('start',lane)
            result.append(lane)
        return result


class PauseAwareReader:
    """Delay response consumption while a lane is paused; upstream work may still finish."""
    def __init__(self,source,stop):
        self.source=source
        self.stop=stop
    def __getattr__(self,key):
        return getattr(self.source,key)
    def _gate(self):
        if not self.stop.checkpoint():raise OSError('子任务已终止')
    def read(self,*args,**kwargs):
        self._gate()
        result=self.source.read(*args,**kwargs)
        self._gate()
        return result
    def readline(self,*args,**kwargs):
        self._gate()
        result=self.source.readline(*args,**kwargs)
        self._gate()
        return result
    def __iter__(self):
        while row:=self.readline():yield row
