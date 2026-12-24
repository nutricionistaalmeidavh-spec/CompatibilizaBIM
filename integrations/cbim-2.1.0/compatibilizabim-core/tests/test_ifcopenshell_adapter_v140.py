from cbim_sdk import CBIMProject
from cbim_sdk.models import Wall,Pipe,Point3D
from compatibilizabim_core.ifc import IFCBridge,IfcOpenShellBridge

def test_ifcopenshell_class_contract_is_explicit():
    wall=Wall(start=Point3D(x=0,y=0),end=Point3D(x=1,y=0),thickness=.1,height=3)
    pipe=Pipe(path=[Point3D(x=0,y=0),Point3D(x=1,y=0)],diameter=.025)
    assert IfcOpenShellBridge.class_for(wall)=='IfcWall'
    assert IfcOpenShellBridge.class_for(pipe)=='IfcPipeSegment'

def test_ifcopenshell_is_the_default_writer_and_validator(tmp_path):
    path=IFCBridge().export(CBIMProject(name='vazio'),tmp_path/'x.ifc')
    assert 'IfcOpenShell' in path.read_text().splitlines()[3]
    result=IFCBridge.validate_with_ifcopenshell(path,express_rules=True)
    assert result['available'] is True and result['valid'] is True
