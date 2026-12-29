"""Lossless compaction of the app's own static, embedded four-view exports."""
import json
import struct


def compact_sheet(raw):
    """Pack neutral colour factors and remove unused uniform UVs.

    This only understands the small subset written by Revon's two-material
    reconstruction. Other layouts bypass the optimisation unchanged.
    """
    if len(raw)<28 or struct.unpack_from("<III",raw)!=(0x46546c67,2,len(raw)):
        return raw
    n,t=struct.unpack_from("<II",raw,12)
    if t!=0x4e4f534a or n+28>len(raw):
        return raw
    size,t=struct.unpack_from("<II",raw,20+n)
    if t!=0x004e4942 or size+n+28!=len(raw):
        return raw
    doc=json.loads(raw[20:20+n])
    if (set(doc)-{"asset","scene","scenes","nodes","materials","meshes","textures","images",
                  "samplers","buffers","accessors","bufferViews","extensionsUsed"} or
            set(doc.get("extensionsUsed",[]))-{"KHR_materials_specular"} or
            len(doc["buffers"])!=1 or len(doc["meshes"])!=1 or
            any("extensions" in m or "skin" in m for m in doc["nodes"]) or
            any("sparse" in a or "bufferView" not in a for a in doc["accessors"]) or
            any("bufferView" not in x for x in doc.get("images",[]))):
        return raw
    data=memoryview(raw)[28+n:]
    def original(i):
        v=doc["bufferViews"][i]
        start=v.get("byteOffset",0)
        return data[start:start+v["byteLength"]]
    def constant(index,format_,value):
        a=doc["accessors"][index]
        v=doc["bufferViews"][a["bufferView"]]
        if (a["componentType"]!=5126 or a["type"]!=format_ or a.get("byteOffset",0)
                or "byteStride" in v or "extensions" in v):
            return False
        if a["count"]*int(format_[-1])*4!=v["byteLength"]:
            return False
        return original(a["bufferView"])==struct.pack("<"+"f"*len(value),*value)*a["count"]

    primitives=doc['meshes'][0]['primitives']
    changed=False
    packed={}
    for p in primitives:
        if "targets" in p or "extensions" in p or "indices" not in p:
            return raw
        attrs=p["attributes"]
        if "COLOR_0" in attrs and "COLOR_1" not in attrs and constant(attrs["COLOR_0"],"VEC3",(1.,1.,1.)):
            # Qt's native importer shares a vertex layout across primitives.
            # Omitting the white factors causes textured faces to turn black.
            # Four normalized bytes reproduce the original factors exactly.
            color=doc["accessors"][attrs["COLOR_0"]]
            view=color["bufferView"]
            if sum(x.get("bufferView")==view for x in doc["accessors"]+doc.get("images",[]))==1:
                packed[view]=b"\xff"*(color["count"]*4)
                color.update(componentType=5121,type="VEC4",normalized=True)
                color.pop("min",None)
                color.pop("max",None)
                changed=True
        if "TEXCOORD_0" in attrs and "TEXCOORD_1" not in attrs:
            material=doc["materials"][p["material"]]
            if 'Texture' not in json.dumps(material) and any(
                    constant(attrs["TEXCOORD_0"],"VEC2",p) for p in ((0.,0.),(0.,1.))):
                del attrs["TEXCOORD_0"]
                changed=True
    if not changed:
        return raw
    used=sorted({i for p in primitives for i in [*p["attributes"].values(),p["indices"]]})
    ids={i:j for j,i in enumerate(used)}
    for p in primitives:
        p['attributes']={k:ids[i] for k,i in p['attributes'].items()}
        p['indices']=ids[p['indices']]
    doc["accessors"]=[doc["accessors"][i] for i in used]
    refs=doc['accessors']+doc.get('images',[])
    views=sorted({a['bufferView'] for a in refs})
    mapping={}
    body=bytearray()
    new_views=[]
    for i in views:
        mapping[i]=len(new_views)
        payload=packed[i] if i in packed else original(i)
        new_views.append({**doc['bufferViews'][i],'byteOffset':len(body),'byteLength':len(payload)})
        body.extend(payload)
        body.extend(b'\0'*(-len(body)%4))
    for a in refs:
        a['bufferView']=mapping[a['bufferView']]
    doc["bufferViews"]=new_views
    doc["buffers"][0]["byteLength"]=len(body)
    header=json.dumps(doc,ensure_ascii=False,separators=(',',':')).encode()
    header+=b' '*(-len(header)%4)
    return (struct.pack("<5I",0x46546c67,2,len(header)+len(body)+28,len(header),0x4e4f534a)
            +header+struct.pack("<II",len(body),0x004e4942)+body)
