"""Limited editable sheet-line and GBK annotation records for Proteus 8.17.

The supported layouts are taken from standalone 2D GRAPHIC lines in 16l8
and default-font text in the Labcenter Triangle Wave example. Only our
canonical records are consumed on open; other records remain unsupported.
"""
import struct

LINE = bytes.fromhex('3d00000034000000000223000000000cf800000000000001ffffff00ffffff000278') + b'2D GRAPHIC\0'
TEXT = (bytes.fromhex('04021900000005c09e00008000000000ffffff00c8c8aa00027f0000000000000000000000000004000a43')
        + bytes.fromhex('60c00700c0190300') + b'Default Font\0' + bytes(20) + bytes.fromhex('440e00'))


def xy(point):
    if len(point) != 2 or not all(isinstance(v,(int,float)) and abs(v)<2000 for v in point):
        raise ValueError('Invalid sheet coordinate in mm')
    return tuple(round(v*100000) for v in point)


def encode(item):
    origin = xy(item['at'])
    lead = b'\x20' + struct.pack('<iiI', *origin, 0)
    if item['kind'] == 'line':
        end = xy(item['to'])
        return lead + LINE + struct.pack('<4i', 0, 0, end[0]-origin[0], end[1]-origin[1])
    if item['kind'] != 'text' or not isinstance(item['text'], str) or not item['text'] or '\0' in item['text']:
        raise ValueError('Expected a line or nonempty sheet text')
    raw = item['text'].encode('gbk') + b'\0'
    height = round(item.get('height_mm',3.5)*100000)
    if not 10000 <= height <= 3000000 or len(raw)>1024:
        raise ValueError('Unsupported sheet text size')
    header = bytearray(TEXT)
    struct.pack_into('<I', header, 43, height)
    size = 8 + len(header) + len(raw)
    return lead + struct.pack('<II',size, size+1) + header + raw


def decode(data, start, limit):
    if data[start:start+1] != b'\x20' or start+23>limit:
        return None
    x,y,rotation,size = struct.unpack_from('<iiII',data,start+1)
    base=start+13; end=base+size
    if rotation or size<16 or end>limit:
        return None
    body=data[base:end]; item={'at':[x/100000,y/100000]}
    if body.startswith(LINE) and len(body) == len(LINE)+16:
        ax,ay,bx,by=struct.unpack_from('<4i',body,len(LINE))
        if ax or ay: return None
        item.update(kind='line',to=[(x+bx)/100000,(y+by)/100000])
    elif body[8:51]==TEXT[:43] and body[55:8+len(TEXT)]==TEXT[47:] and body[-1:]==b'\0':
        try:
            item.update(kind='text',height_mm=struct.unpack_from('<I',body,51)[0]/100000,
                        text=body[8+len(TEXT):-1].decode('gbk'))
        except UnicodeError:
            return None
    else:
        return None
    try:
        return (item,end) if encode(item)==data[start:end] else None
    except (ValueError,UnicodeError):
        return None
