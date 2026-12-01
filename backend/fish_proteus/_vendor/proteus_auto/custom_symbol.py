"""Build a native, schematic-only connector from explicit dimensions and pin labels.

It contains pin geometry and no device model, firmware or implied simulation.
"""
import struct
from .sheet_art import xy


def connector_body(spec):
    width,height = xy(spec['size_mm'])
    if min(width,height)<=0 or not 1<=len(spec['pins'])<=128:
        raise ValueError('Invalid custom symbol dimensions or pin count')
    # Native rectangular component artwork and origin marker, same base styles as MICRO:8086.
    rectangle=bytes.fromhex('400000003800000001022200000000c09e00008000000000c2c2a400c2c2a400027f')+b'COMPONENT\0'+struct.pack('<iiIii',0,-height,0,width,height)
    origin=bytes.fromhex('30000000300000000802000000000000000000000000000000000000')+b'$MKRORIGIN\0'+bytes(9)
    shapes=rectangle+origin
    graphics=struct.pack('<III',12+len(shapes),2,1)+shapes
    pins=bytearray(); names=set()
    for pin in spec['pins']:
        name=pin['name'].encode('ascii'); number=pin.get('number','').encode('ascii'); side=pin.get('side','right')
        if name in names or not name or b'\0' in name+number or side not in ('left','right'):
            raise ValueError('Invalid or duplicate custom connector pin')
        names.add(name); y=xy([0,pin['y_mm']])[1]
        if not -height<=y<=0:raise ValueError('Pin outside custom connector body')
        bus=bool(pin.get('bus')); glyph=b'$PINBUS' if bus else b'$PINDEFAULT'
        pins.extend(struct.pack('<IiiI',1795 if bus else 3584, width if side=='right' else 0, y,65536 if side=='right' else 0))
        pins.extend(glyph+b'\0'+name+b'\0'+number+b'\0')
    geometry=struct.pack('<4H',len(names),0,1,1)+graphics+pins
    props=b'{*DEVICE}\n{PREFIX=P}\n{*INDEX}\n{CAT=Connectors}\n{DESC=Custom drawing-only connector}\n\0'
    return struct.pack('<II',12+len(geometry)+len(props),8+len(geometry))+geometry+struct.pack('<I',len(props))+props
