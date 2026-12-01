"""Place physical junctions at registered grid coordinates and audit the saved sheet."""
from collections import Counter
from ._vendor.proteus_auto.net_objects import decode_net_objects


def apply_routes(circuit, rules, pitch):
    def snap(value):
        return round(value / pitch) * pitch
    def pin_data(endpoint):
        ref, name = endpoint
        return next(pin for pin in circuit.pins(ref) if pin['name'] == name)
    for rule in rules:
        pins = [tuple(name.split('.', 1)) for name in rule['pins']]
        points = {p: tuple(pin_data(p)['position']) for p in pins}
        if len(points) != len(pins) or len(pins) < 3:
            raise ValueError('A physical junction route needs at least three distinct pins')
        retained = []
        for edge in circuit._connections:
            ends = {edge['first'], edge['second']}
            if ends.issubset(points):continue
            if ends.intersection(points):raise ValueError('Route straddles a separately wired group')
            retained.append(edge)
        terms=[t for t in circuit._terminals if t.get('pin') in points]
        circuit._terminals=[t for t in circuit._terminals if t not in terms]
        kind=rule['kind']; axis=0 if kind=='horizontal_rail' else 1
        if kind=='tee':
            left,right,branch=pins; a,b,c=[points[p] for p in pins]
            if a[1]!=b[1] or not min(a[0],b[0]) < c[0] < max(a[0],b[0]):raise ValueError('Tee pins not aligned or branch outside the span')
            nodes=[(c[0],a[1])]; paths={p:[points[p],nodes[0]] for p in pins}
        elif kind=='cross':
            if len(pins)!=4:raise ValueError('Cross requires four pins')
            node=tuple(snap(round(v*100000)) for v in rule['at_mm']);nodes=[node];paths={p:[points[p],node] for p in pins}
        elif kind in ('horizontal_rail','vertical_rail'):
            fixed=snap(round(rule['at_mm']*100000));paths={}
            for p,(x,y) in points.items():paths[p]=[(x,y),(x,fixed) if axis==0 else (fixed,y)]
            nodes=sorted({v[-1] for v in paths.values()});
        else:raise ValueError('Unknown junction route: '+kind)
        links=[{'first':a,'second':b,'points':[a,b]} for a,b in zip(nodes,nodes[1:])]
        layout={'junctions':nodes,'paths':paths,'links':links}
        if rule.get('ground'):
            contact=tuple(snap(round(v*100000)) for v in rule['ground']); anchor=min(nodes,key=lambda n:sum(abs(i-j) for i,j in zip(n,contact)))
            # GND contact and nearest rail node may require an orthogonal corner.
            route=[contact,(contact[0],anchor[1]),anchor] if axis==0 else [contact,(anchor[0],contact[1]),anchor]
            route=[q for i,q in enumerate(route) if not i or q!=route[i-1]]
            term_id='GND_'+pins[0][0]; term={'id':term_id,'kind':'ground','name':'GND','pin':pins[0],'position':contact,'rotation':0 if contact[1]<anchor[1] else 1800,'preserve_geometry':True}
            circuit._terminals.append(term); paths[('@TERMINAL_'+term_id,'PIN')]=route
        for i,p in enumerate(pins[1:]):
            edge={'first':pins[0],'second':p,'points':None,'preserve_geometry':True}
            if not i:edge['layout']=layout
            retained.append(edge)
        circuit._connections=retained


def audit(path,circuit,pitch,rules):
    data=decode_net_objects(path); off=[]
    def check(name,p):
        if any(x%pitch for x in p):off.append((name,p))
    for part in circuit.components():
        for pin in circuit.pins(part['ref']):check(part['ref']+'.'+pin['name'],pin['position'])
    for w in data['wires']:
        for point in w['points']:check('wire',point)
    for j in data['junctions']:check('junction',j['position'])
    if off:raise ValueError(f'{len(off)} coordinates off grid: {off[:12]}')
    if rules:
        junctions={j['offset']:j for j in data['junctions']}; wires={w['offset']:w for w in data['wires']}; by_pin={tuple(p):w for w in wires.values() for p in w.get('pin_references',[])}
        for rule in rules:
            names=[tuple(p.split('.',1)) for p in rule['pins']]; pending=[by_pin[names[0]]['offset']];seen=set()
            while pending:
                w=pending.pop()
                if w in seen:continue
                seen.add(w)
                for ji in wires[w]['junction_indices']:pending.extend(data['junctions'][ji]['wires'])
            if any(by_pin[n]['offset'] not in seen for n in names):raise ValueError(f'Physically open junction group {names}')
    return {'grid_mm':pitch/100000,'off_grid':len(off),'physical_routes':len(rules),'node_degrees':dict(Counter(len(j['wires']) for j in data['junctions']))}
