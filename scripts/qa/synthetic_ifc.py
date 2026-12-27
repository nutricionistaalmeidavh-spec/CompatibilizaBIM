"""IFC sintético para testar o visualizador: python synthetic_ifc.py saida.ifc MEGABYTES."""
import sys, math, uuid, time
import ifcopenshell, ifcopenshell.guid
out, target = sys.argv[1], int(float(sys.argv[2]) * 1048576)
g = lambda: ifcopenshell.guid.compress(uuid.uuid4().hex)
f = open(out, 'w'); n = [0]
f.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');\nFILE_NAME('big.ifc','2026-12-27T00:00:00',('qa'),('qa'),'qa','qa','');\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n")
def e(s):
    n[0] += 1; f.write(f"#{n[0]}={s};\n"); return f"#{n[0]}"
u = [e("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)"), e("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)"), e("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)"), e("IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.)")]
ua = e(f"IFCUNITASSIGNMENT(({','.join(u)}))")
pt = lambda *c: e("IFCCARTESIANPOINT((%s))" % ','.join('%.6f' % x for x in c))
z = e("IFCDIRECTION((0.,0.,1.))"); x = e("IFCDIRECTION((1.,0.,0.))")
def ax(p, d=z, r=x): return e(f"IFCAXIS2PLACEMENT3D({p},{d},{r})")
o = pt(0, 0, 0); a0 = ax(o)
ctx = e(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,{a0},$)")
body = e(f"IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,{ctx},$,.MODEL_VIEW.,$)")
proj = e(f"IFCPROJECT('{g()}',$,'Teste de carga',$,$,$,$,({ctx}),{ua})")
def lp(rel, p, d=z, r=x): return e(f"IFCLOCALPLACEMENT({rel or '$'},{ax(p, d, r)})")
sp = lp(None, o)
site = e(f"IFCSITE('{g()}',$,'Terreno',$,$,{sp},$,$,.ELEMENT.,$,$,$,$,$)"); bld = e(f"IFCBUILDING('{g()}',$,'Torre',$,$,{sp},$,$,.ELEMENT.,$,$,$)")
e(f"IFCRELAGGREGATES('{g()}',$,$,$,{proj},({site}))"); e(f"IFCRELAGGREGATES('{g()}',$,$,$,{site},({bld}))")
def shape(items, kind='SweptSolid'): return e(f"IFCPRODUCTDEFINITIONSHAPE($,$,({e(f'IFCSHAPEREPRESENTATION({body},{chr(39)}Body{chr(39)},{chr(39)}{kind}{chr(39)},({items}))')}))")
o2 = pt(0, 0)
def box(a, b, h): return e(f"IFCEXTRUDEDAREASOLID({e(f'IFCRECTANGLEPROFILEDEF(.AREA.,$,{e(f"IFCAXIS2PLACEMENT2D({o2},$)")},{a:.4f},{b:.4f})')},{a0},{z},{h:.4f})")
def cyl(r, h): return e(f"IFCEXTRUDEDAREASOLID({e(f'IFCCIRCLEPROFILEDEF(.AREA.,$,{e(f"IFCAXIS2PLACEMENT2D({o2},$)")},{r:.4f})')},{a0},{z},{h:.4f})")
def facet(r, h, k):
    """Peça detalhada, como louça ou equipamento exportado do Revit."""
    ps = [[pt(r*math.cos(2*math.pi*i/k)*math.sin(math.pi*(j+.5)/k), r*math.sin(2*math.pi*i/k)*math.sin(math.pi*(j+.5)/k), h/2-h/2*math.cos(math.pi*(j+.5)/k)) for i in range(k)] for j in range(k)]
    fs = []
    def face(l): fs.append(e(f"IFCFACE(({e(f'IFCFACEOUTERBOUND({e(f"IFCPOLYLOOP(({",".join(l)}))")},.T.)')}))"))
    for j in range(k-1):
        for i in range(k): face([ps[j][i], ps[j][(i+1) % k], ps[j+1][(i+1) % k], ps[j+1][i]])
    face(ps[0][::-1]); face(ps[-1])
    return e(f"IFCFACETEDBREP({e(f'IFCCLOSEDSHELL(({",".join(fs)}))')})")
def pset(obj, i):
    ps = [e(f"IFCPROPERTYSINGLEVALUE('{k}',$,{v},$)") for k, v in (('Codigo', f"IFCLABEL('E-{i}')"), ('Material', "IFCLABEL('Conforme projeto')"), ('Diametro', 'IFCREAL(%d.)' % (20 + i % 5 * 15)), ('Revisao', "IFCLABEL('R00')"))]
    s = e(f"IFCPROPERTYSET('{g()}',$,'CBIM_Dados',$,({','.join(ps)}))"); e(f"IFCRELDEFINESBYPROPERTIES('{g()}',$,$,$,({obj}),{s})")
storeys = []; count = 0; level = 0; t0 = time.time()
while f.tell() < target:
    h = level*3.; pl = lp(sp, pt(0, 0, h)); st = e(f"IFCBUILDINGSTOREY('{g()}',$,'Pavimento {level+1:03d}',$,$,{pl},$,$,.ELEMENT.,{h:.2f})"); storeys.append(st); inside = []
    def add(kind, name, p, rep, tail, d=z, r=x):
        global count
        count += 1; q = e(f"{kind}('{g()}',$,'{name} {count}',$,$,{lp(pl, p, d, r)},{rep},$,{tail})"); inside.append(q); pset(q, count); return q
    add('IFCSLAB', 'Laje', pt(20, 15, 0), shape(box(40, 30, .15)), '.FLOOR.')
    for i in range(9):
        for j in range(7): add('IFCCOLUMN', 'Pilar', pt(i*5, j*5, .15), shape(cyl(.2, 2.85) if i % 2 else box(.3, .6, 2.85)), '.COLUMN.')
    for j in range(7):
        for i in range(8):
            w = add('IFCWALL', 'Parede', pt(2.5+i*5, j*5, .15), shape(box(4.6, .15, 2.85)), '.STANDARD.')
            v = e(f"IFCOPENINGELEMENT('{g()}',$,'Vao',$,$,{lp(pl, pt(2.5+i*5, j*5, .15+(.9 if j % 2 else 0)))},{shape(box(.9, .4, 1.2 if j % 2 else 2.1))},$,.OPENING.)"); e(f"IFCRELVOIDSELEMENT('{g()}',$,$,$,{w},{v})")
    for i in range(80): add('IFCPIPESEGMENT', 'Tubo', pt(.5, .4*i, 2.6), shape(cyl(.01+.01*(i % 5), 38)), '.RIGIDSEGMENT.', x, z)
    for i in range(12): add('IFCSANITARYTERMINAL', 'Louca', pt(2+i*3, 2.5, .15), shape(facet(.25, .45, 16 + i % 3), 'Brep'), '.WCSEAT.')
    e(f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{g()}',$,$,$,({','.join(inside)}),{st})"); level += 1
e(f"IFCRELAGGREGATES('{g()}',$,$,$,{bld},({','.join(storeys)}))")
f.write("ENDSEC;\nEND-ISO-10303-21;\n"); f.close(); print(count, 'elementos', level, 'pavimentos', round(time.time()-t0, 1), 's')
