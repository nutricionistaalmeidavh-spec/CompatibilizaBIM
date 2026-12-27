import json
from dataclasses import dataclass,field
from cbim_sdk import CBIMProject
from cbim_sdk.models import Beam,Column,Door,Equipment,Fitting,Furniture,Opening,Pipe,Point3D,SanitaryTerminal,Slab,Space,Stair,Storey,Wall,Window
@dataclass(frozen=True)
class LevelDefinition:
    name:str; elevation:float; height:float; layer_patterns:tuple[str,...]=field(default_factory=tuple)
    # Retângulo da planta deste pavimento no desenho e um ponto que se repete em todas, em metros.
    area:tuple[float,float,float,float]|None=None; origin:tuple[float,float]|None=None
def _point(el):
    for name in ('position','center','start'):
        if hasattr(el,name):return getattr(el,name)
    points=getattr(el,'path',None) or getattr(el,'boundary',None)
    return points[0] if points else None
class Levels3DReconstructor:
    def apply(self,project:CBIMProject,levels:list[LevelDefinition])->CBIMProject:
        # Chamado mais de uma vez no mesmo projeto: a altura de cada peça é sempre relativa ao pavimento.
        previous={s.id:s.elevation for s in project.storeys}
        if not levels:raise ValueError('At least one level is required')
        levels=sorted(levels,key=lambda x:x.elevation); bid=project.buildings[0].id if project.buildings else None; storeys=[Storey(name=l.name,building_id=bid,elevation=l.elevation,height=l.height) for l in levels]
        by_area=any(l.area for l in levels)
        def level_for(el):
            q=_point(el)
            if by_area and q is not None:
                for i,l in enumerate(levels):
                    if l.area and l.area[0]<=q.x<=l.area[2] and l.area[1]<=q.y<=l.area[3]:return i
            layers=' '.join((r.layer or '') for r in el.source_refs).upper()
            for i,l in enumerate(levels):
                if l.layer_patterns and any(p.upper() in layers for p in l.layer_patterns):return i
            return 0
        out=[]
        for el in project.elements:
            i=level_for(el);l=levels[i]; s=storeys[i];old=previous.get(el.storey_id,0.); d=el.model_dump(mode='python',exclude={'length'});d['storey_id']=s.id;z=l.elevation
            if isinstance(el,Wall):d.update(start=Point3D(x=el.start.x,y=el.start.y,z=z),end=Point3D(x=el.end.x,y=el.end.y,z=z),height=l.height)
            elif isinstance(el,Column):d.update(center=Point3D(x=el.center.x,y=el.center.y,z=z),height=l.height)
            elif isinstance(el,Beam):d.update(start=Point3D(x=el.start.x,y=el.start.y,z=z+l.height),end=Point3D(x=el.end.x,y=el.end.y,z=z+l.height))
            elif isinstance(el,Slab):d['boundary']=[Point3D(x=q.x,y=q.y,z=z) for q in el.boundary]
            elif isinstance(el,Stair):d.update(boundary=[Point3D(x=q.x,y=q.y,z=z) for q in el.boundary],height=l.height)
            elif isinstance(el,(SanitaryTerminal,Furniture,Fitting,Equipment)):d['position']=Point3D(x=el.position.x,y=el.position.y,z=z+el.position.z-old)
            elif isinstance(el,(Door,Window,Opening)):d['position']=Point3D(x=el.position.x,y=el.position.y,z=z+el.position.z-old)
            elif isinstance(el,Space):d.update(boundary=[Point3D(x=q.x,y=q.y,z=z) for q in el.boundary],height=l.height)
            elif isinstance(el,Pipe):d['path']=[Point3D(x=q.x,y=q.y,z=z+q.z-old) for q in el.path]
            out.append(type(el).model_validate(d))
        data=project.model_dump(mode='python',exclude_computed_fields=True);data['storeys']=[s.model_dump(mode='python') for s in storeys];data['elements']=[e.model_dump(mode='python',exclude={'length'}) for e in out]
        return CBIMProject.model_validate(data)
    def align(self,project:CBIMProject,levels:list[LevelDefinition])->CBIMProject:
        """Empilha as plantas desenhadas lado a lado, pelo ponto comum informado em cada uma."""
        ordered=sorted(levels,key=lambda x:x.elevation);base=next((l.origin for l in ordered if l.origin),None)
        offsets={s.id:(round(base[0]-l.origin[0],6),round(base[1]-l.origin[1],6)) for l,s in zip(ordered,project.storeys) if base and l.origin and l.origin!=base}
        if not offsets:return project
        def move(value,dx,dy):
            if isinstance(value,dict) and {'x','y','z'}<=set(value):return {**value,'x':value['x']+dx,'y':value['y']+dy}
            return [move(v,dx,dy) for v in value] if isinstance(value,list) else value
        data=project.model_dump(mode='python',exclude_computed_fields=True)
        for element in data['elements']:
            shift=offsets.get(element.get('storey_id'))
            if not shift:continue
            for name in ('position','center','start','end','path','boundary'):
                if name in element:element[name]=move(element[name],*shift)
            for name,delta in zip(('vertical_anchor_x','vertical_anchor_y'),shift):
                if element['properties'].get(name) is not None:element['properties'][name]+=delta
        data['metadata']['storey_offsets_m']=json.dumps(offsets)
        return CBIMProject.model_validate(data)
