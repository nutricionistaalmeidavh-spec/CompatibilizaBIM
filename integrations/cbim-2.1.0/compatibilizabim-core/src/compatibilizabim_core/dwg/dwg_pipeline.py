from __future__ import annotations
from pathlib import Path
from time import perf_counter
from pydantic import BaseModel,ConfigDict
from .native_xref import DWGNativeXrefResolver
from ..pipeline import CADToCBIMPipeline
from ..ifc import IFCBridge
from ..ifc.requirements import RequirementReport,check_requirements
from ..layers import DrawingSetup,DrawingSurvey,apply_materials,apply_setup,survey_drawing
from ..runtime_metrics import rss_mb
from ..cad.scale import ScaleAssessment,ScaleConfirmation,ScaleNotConfirmed,assess_scale,confirm_scale

class DWGPipelineResult(BaseModel):
    model_config=ConfigDict(arbitrary_types_allowed=True)
    diagnostics:object
    xref_missing:list[str]
    canonical_document:object
    topology:object
    project:object
    ifc_path:str|None=None
    ifc_sanity:dict|None=None
    timings:dict[str,float]={}
    scale:ScaleAssessment|None=None
    survey:DrawingSurvey|None=None
    requirements:RequirementReport|None=None

class DWGToCBIMPipeline:
    def __init__(self, importer, *, cad_pipeline=None, ifc_bridge=None):
        self.importer=importer; self.cad_pipeline=cad_pipeline or CADToCBIMPipeline(); self.ifc_bridge=ifc_bridge or IFCBridge()
    @staticmethod
    def _emit(progress,stage,status,elapsed=None,**detail):
        mem=rss_mb()
        if mem is not None:detail.setdefault('rss_mb',mem)
        if progress: progress(stage,status,elapsed,detail)
    def run(self,source:str|Path,*,resolve_xrefs:bool=True,export_ifc:str|Path|None=None,progress=None,scale_confirmation:ScaleConfirmation|None=None,require_scale_confirmation:bool=False,setup:DrawingSetup|None=None,office_profiles=None,ids_path=None,**kwargs):
        source=Path(source); timings={}
        if export_ifc is not None:self.ifc_bridge.require_available()
        t=perf_counter();self._emit(progress,'dwg_import','start');base=self.importer.read_result(source);timings['dwg_import']=perf_counter()-t;self._emit(progress,'dwg_import','done',timings['dwg_import'],entities=len(base.document.entities),coverage=getattr(base.diagnostics,'coverage',None))
        unit_name=getattr(base.diagnostics,'unit_name',None)
        scale=assess_scale(base.document,unit_name=unit_name,unit_scale=getattr(base.diagnostics,'unit_scale_to_m',None))
        # Pare aqui: reconhecer com a escala errada cria bitola, conexão e quantidade falsas.
        if require_scale_confirmation and scale_confirmation is None: raise ScaleNotConfirmed(scale,survey_drawing(base.document,scale_to_m=scale.scale_to_m,profiles=office_profiles))
        missing=[];document=base.document
        if resolve_xrefs and base.xrefs:
            t=perf_counter();self._emit(progress,'xref','start');document,missing,_=DWGNativeXrefResolver(self.importer).compose(source);timings['xref']=perf_counter()-t;self._emit(progress,'xref','done',timings['xref'],missing=len(missing))
        if scale_confirmation is not None: document,scale=confirm_scale(document,scale,scale_confirmation)
        else: document=document.model_copy(update={'metadata':{**document.metadata,'scale_status':scale.status}})
        # O levantamento mostra o desenho como ele veio; a confirmação só muda o que é reconhecido.
        survey=survey_drawing(document,scale_to_m=scale.scale_to_m,profiles=office_profiles)
        if setup is not None:
            document=apply_setup(document.model_copy(update={'metadata':{**document.metadata,'scale_to_m':scale.scale_to_m}}),setup)
            if setup.storeys:kwargs['levels']=setup.levels(scale.scale_to_m)
        stage_times={}
        def cad_progress(stage,status,elapsed,detail):
            if status=='done' and elapsed is not None: stage_times[stage]=elapsed
            self._emit(progress,stage,status,elapsed,**detail)
        cad,topo,project=self.cad_pipeline.run(document,progress=cad_progress,**kwargs);timings.update(stage_times)
        if setup is not None:project=apply_materials(project,setup)
        ifc_path=None; sanity=None; requirements=None
        if export_ifc is not None:
            t=perf_counter();self._emit(progress,'ifc_export','start');target=self.ifc_bridge.export(project,export_ifc); ifc_path=str(target); sanity=self.ifc_bridge.sanity_check(target)
            try:
                ios=self.ifc_bridge.validate_with_ifcopenshell(target)
                if ios.get('available'): sanity={**sanity,'ifcopenshell_valid':ios.get('valid'),'ifcopenshell_issues':len(ios.get('issues',[]))}
            except Exception as exc:
                sanity={**(sanity or {}),'ifcopenshell_validation_error':str(exc)}
            requirements=check_requirements(target,ids_path)
            timings['ifc_export']=perf_counter()-t;self._emit(progress,'ifc_export','done',timings['ifc_export'],entity_count=(sanity or {}).get('entity_count',0),ifcopenshell_valid=(sanity or {}).get('ifcopenshell_valid'))
        return DWGPipelineResult(diagnostics=base.diagnostics,xref_missing=missing,canonical_document=cad,topology=topo,project=project,ifc_path=ifc_path,ifc_sanity=sanity,timings=timings,scale=scale,survey=survey,requirements=requirements)
