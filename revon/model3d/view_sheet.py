"""Shared four-view registration on the desktop and in Blender.
The row detector intentionally rejects uncertain layouts rather than
silently assigning text, a colour strip or a prop sheet to one camera.
"""
from __future__ import annotations

from collections import deque
import math

VIEWS = ("front","left","back","right")


def validate_boxes(boxes, size=None):
    if not isinstance(boxes,dict) or set(boxes)!=set(VIEWS):
        raise ValueError("四个视图须分别提供 front、left、back、right 原图坐标。")
    result={}
    for name in VIEWS:
        box=boxes[name]
        if not isinstance(box,(list,tuple)) or len(box)!=4 or any(type(n) is not int for n in box):
            raise ValueError(f"{name} 须为四个整数像素坐标。")
        x,y,r,b=box
        if (min(x,y)<0 or min(r-x,b-y)<16 or (size and (r>size[0] or b>size[1]))):
            raise ValueError(f"{name} 视图越界或范围过小。")
        for a,c,d,e in result.values():
            if min(r,d)>max(x,a) and min(b,e)>max(y,c):
                raise ValueError("视图框不能重叠。请用四个独立的主体范围。")
        result[name]=list(box)
    return result


def _choose_row(candidates,width,height):
    rows = {}
    for ref in candidates:
        h = ref[3]-ref[1]
        group = [b for b in candidates if abs(b[3]-ref[3])<.115*h and
                 abs(b[1]-ref[1])<.18*h and .76*h <= b[3]-b[1] <= 1.26*h]
        group.sort(key=lambda b:b[0])
        if len(group)!=4 or any(a[2]>b[0] for a,b in zip(group,group[1:])):
            continue
        if group[-1][2]-group[0][0]<width*.47:
            continue
        areas=[b[4] for b in group]
        if min(areas)<max(areas)*.24:
            continue
        rows[tuple(group)]=sum(areas)
    ranked=sorted(rows,key=rows.get,reverse=True)
    if not ranked or (len(ranked)>1 and rows[ranked[1]]>.58*rows[ranked[0]]):
        raise ValueError("未找到唯一一行四个高度相近的主体。请核对顺序并传 view_boxes_px，不能将整页均分。")
    row=ranked[0]
    pad=max(3,round(min(b[3]-b[1] for b in row)*.022))
    result={}
    for i,(x,y,r,b,_) in enumerate(row):
        lo=(row[i-1][2]+x)//2 if i else 0
        hi=(row[i+1][0]+r)//2 if i<3 else width
        result[VIEWS[i]]=[max(x-pad,lo),max(y-pad,0),min(r+pad,hi),min(b+pad,height)]
    return validate_boxes(result,(width,height))


def _auto_detect_4_views(rgb,alpha=None,bg_tol=.095):
    import numpy as np
    h,w = rgb.shape[:2]
    stride = max(1,math.ceil(max(w,h)/940))
    small = rgb[::stride,::stride,:]
    sh,sw=small.shape[:2]
    if alpha is not None:
        mask=alpha[::stride,::stride]>.35
    else:
        border=np.concatenate([m.reshape(-1,3) for m in
                              (small[:3],small[-3:],small[:,:3],small[:,-3:])])
        bg=np.median(border,axis=0)
        mask=np.linalg.norm(small-bg,axis=2)>=bg_tol
    # Flood on a bounded copy. Keep geometry and accents separate until we
    # can compare height, baseline, width and amount of foreground.
    mask=np.pad(mask,1)
    rects=[]
    for y,x in zip(*np.nonzero(mask)):
        if not mask[y,x]:
            continue
        left=right=int(x)
        top=bottom=int(y)
        mask[y,x]=False
        pending=[(left,top)]
        area=0
        while pending:
            a,b=pending.pop()
            area+=1
            if a<left:left=a
            if a>right:right=a
            if b>bottom:bottom=b
            for u,v in ((a-1,b),(a+1,b),(a,b+1),(a,b-1)):
                if mask[v,u]:
                    mask[v,u]=False
                    pending.append((u,v))
        if (area>=.008*sh*sw and bottom-top>=.21*sh and
                .032*sw<right-left<.53*sw):
            rects.append(((left-1)*stride,(top-1)*stride,min(w,right*stride),min(h,bottom*stride),area))
    return _choose_row(rects,w,h)


def _border_fg_mask(rgb: np.ndarray, alpha: np.ndarray | None = None, bg_tol: float = 0.095) -> np.ndarray:
    """Extract clean largest-component foreground boolean mask on any uniform/near-uniform background."""
    import numpy as np
    h, w, _ = rgb.shape
    if alpha is not None:
        fg = alpha > 0.35
    else:
        # Estimate background color from all 4 outer 4-pixel border strips
        strips = np.concatenate([
            rgb[:4, :, :].reshape(-1, 3),
            rgb[-4:, :, :].reshape(-1, 3),
            rgb[:, :4, :].reshape(-1, 3),
            rgb[:, -4:, :].reshape(-1, 3),
        ], axis=0)
        bg_col = np.median(strips, axis=0)
        dist = np.linalg.norm(rgb - bg_col[None, None, :], axis=2)
        is_bg_cand = dist < bg_tol

        # Flood-fill border-connected background
        visited = np.zeros((h, w), dtype=bool)
        is_bg = np.zeros((h, w), dtype=bool)
        q = deque()
        for x in range(w):
            for y in (0, h - 1):
                if is_bg_cand[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    is_bg[y, x] = True
                    q.append((y, x))
        for y in range(h):
            for x in (0, w - 1):
                if is_bg_cand[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    is_bg[y, x] = True
                    q.append((y, x))
        while q:
            cy, cx = q.popleft()
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_bg_cand[ny, nx]:
                    visited[ny, nx] = True
                    is_bg[ny, nx] = True
                    q.append((ny, nx))
        fg = ~is_bg

    # Keep only the largest connected foreground component (drops tiny stray text/dust)
    comp = np.zeros((h, w), dtype=np.int32)
    best_id, best_cnt = 0, 0
    cid = 0
    for y in range(h):
        for x in range(w):
            if fg[y, x] and comp[y, x] == 0:
                cid += 1
                q = deque([(y, x)])
                comp[y, x] = cid
                cnt = 0
                while q:
                    cy, cx = q.popleft()
                    cnt += 1
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and comp[ny, nx] == 0:
                            comp[ny, nx] = cid
                            q.append((ny, nx))
                if cnt > best_cnt:
                    best_cnt = cnt
                    best_id = cid
    if best_id == 0:
        return fg
    return comp == best_id
