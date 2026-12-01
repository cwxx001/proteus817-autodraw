"""Native local bus spines with labelled scalar taps, as in the 8086 demo sheet."""
from collections import defaultdict
import struct
from .proteus_project import _need
from .wire_codec import wire_record

BUS_HEADER = bytes.fromhex('01 21 00 00 00 00 50 53 02 00 00 00 c0 00 01 ff ff ff 00 ff ff ff 00 02 7f') + b'BUS WIRE\0\0\0'


def attach_spines(body, base, objects, parts, terminals, spines):
    result = bytearray(body)
    lookup = {part['ref']:(part,obj) for part,obj in zip(parts,objects)}
    for spec in spines:
        taps=[]
        for pin in spec['pins']:
            ref,name=pin.split('.',1); part,obj=lookup[ref]; template=part['template']
            names=[key for key,_ in template['pins']]; i=names.index(name)
            prefix=obj[:-4*len(names)]; offset=result.find(prefix)
            _need(offset >= 0 and result.find(prefix,offset+1)<0,'Ambiguous component position in native sheet')
            pointer=offset+len(prefix)+i*4
            _need(struct.unpack_from('<I',result,pointer)[0]==0,'Bus tap also has an explicit wire')
            dx,dy=template['pin_offsets'][name]; x,y=part['x']+dx,part['y']+dy
            node=(round(spec['x_mm']*100000),y)
            direction=template['pin_directions'][name]
            _need(direction==((node[0]>x)-(node[0]<x),0), 'Bus spine must face all tap pins')
            terminal=terminals[pin]; label=terminal['name']; _need(label and terminal['kind'] in ('label','bidir','output','input'),'Need a named scalar net for each tap')
            taps.append((pointer,node,wire_record([(x,y),node],[{'text':label,'auto_position':True}])))
        _need(len({p[1] for p in taps})==len(taps) and len(taps)>=2,'Bus taps need distinct rows')
        taps.sort(key=lambda row: -row[1][1]); links = [[] for _ in taps]
        blocks = []; offset = base + len(result)
        for i, (pointer, node, wire) in enumerate(taps):
            offset += 25
            block = bytearray(wire)
            links[i].append(offset)
            struct.pack_into('<I', result, pointer, offset)
            if i:
                at = offset + len(wire)
                links[i-1].append(at); links[i].append(at)
                block.extend(BUS_HEADER + struct.pack('<H4i', 2, *taps[i-1][1], *node))
            blocks.append(block); offset += len(block)
        for row, refs, block in zip(taps, links, blocks):
            result.extend(b'\x01' + struct.pack('<2i4I', *row[1], *(refs+[0]*(4-len(refs)))))
            result.extend(block)
    return bytes(result)


def extract_spines(wires,junctions,pointers):
    # Recognise a straight spine only when each tap actually references a labelled wire and a real component pin.
    pin_for={address:pin for pin,address in pointers.items() if address}
    nodes={j['offset']:j for j in junctions}; by_bus=defaultdict(list)
    for j in junctions:
        for w in j['wires']:
            if wires[w].get('bus'):by_bus[w].append(j['offset'])
    candidates={i for i,j in nodes.items() if any(wires[w].get('bus') for w in j['wires'])}
    specs=[]; synthetic=[]; consumed=set(); used_nodes=set()
    while candidates:
        todo=[candidates.pop()]; group=set(todo)
        while todo:
            for w in nodes[todo.pop()]['wires']:
                for other in by_bus.get(w,[]):
                    if other not in group:
                        group.add(other); candidates.discard(other);todo.append(other)
        rows=sorted((nodes[i] for i in group),key=lambda j:-j['position'][1]);pins=[]; terms=[]; offsets=set()
        if len(rows)<2 or len({j['position'][0] for j in rows})!=1:continue
        for i,j in enumerate(rows):
            wids=j['wires']; singles=[w for w in wids if not wires[w].get('bus')]; buses=[w for w in wids if wires[w].get('bus')]
            if len(singles)!=1:break
            w=singles[0]; wire=wires[w]; pin=pin_for.get(w)
            neighbors={rows[k]['offset'] for k in (i-1,i+1) if 0<=k<len(rows)}
            if {n for b in buses for n in by_bus[b] if n!=j['offset']}!=neighbors or any(len(by_bus[b])!=2 for b in buses):break
            if not pin or len(wire['labels'])!=1 or len(wire['points'])!=2 or wire['points'][-1]!=j['position']:break
            pins.append('.'.join(pin)); terms.append(dict(kind='label',name=wire['labels'][0]['text'],pin=pin));offsets.update(wids)
        else:
            specs.append(dict(x_mm=rows[0]['position'][0]/100000,pins=pins)); synthetic.extend(terms);consumed.update(offsets);used_nodes.update(group)
    return specs,synthetic,consumed,used_nodes
