from __future__ import annotations
import os, shutil, subprocess
from collections import Counter
from pathlib import Path
import ezdxf
from ..cad.dxf import DXFImporter
from ..cad.dxf_coverage import coverage_notes,dxf_coverage
from ..cad.text import decode_cad_text
from .models import BridgePayload,DWGImportResult

class ACadSharpBridgeUnavailable(RuntimeError): pass
class ACadSharpBridgeError(RuntimeError): pass

def _decode_texts(entities:list[dict])->None:
    # A ponte entrega o texto cru do DWG ("%%C100"); o original fica guardado para conferência.
    for entity in entities:
        if entity.get('kind')!='text': continue
        raw=entity['text'];clean=decode_cad_text(raw)
        if clean!=raw: entity['text']=clean;entity['metadata']={**entity.get('metadata',{}),'raw_text':raw}

def _with_warning(result:DWGImportResult,reason:str)->DWGImportResult:
    note=reason+'. Usei a leitura simplificada, sem cotas, atributos de bloco e setas.'
    return result.model_copy(update={'diagnostics':result.diagnostics.model_copy(update={'warnings':[*result.diagnostics.warnings,note]})})

def result_from_dxf(dxf:Path,fallback:DWGImportResult,source:Path)->DWGImportResult:
    """Lê a cópia em DXF com ezdxf. Se ela tiver menos que o JSON da ponte, vale o JSON."""
    try:
        drawing=ezdxf.readfile(dxf);document=DXFImporter().convert(drawing,dxf)
    except Exception as exc:
        # Um DWG estranho pode gerar um DXF que a ezdxf recusa; a conversão segue pela reserva.
        return _with_warning(fallback,f'A cópia em DXF não abriu ({type(exc).__name__}: {str(exc)[:160]})')
    coverage=dxf_coverage(drawing,document)
    expected=Counter(e.kind for e in fallback.document.entities);found=coverage['by_canonical_kind']
    # Curva espelhada vira polilinha, então as curvas são contadas juntas.
    curves=('arc','circle','polyline','spline')
    lost=[k for k in ('line','text','insert') if found.get(k,0)<expected[k]]
    if sum(found.get(k,0) for k in curves)<sum(expected[k] for k in curves): lost.append('curvas')
    if lost: return _with_warning(fallback,'A cópia em DXF veio com menos peças que o DWG ('+', '.join(lost)+')')
    scale=float(document.metadata['scale_to_m'])
    if abs(scale-fallback.diagnostics.unit_scale_to_m)>1e-9*max(1,scale): return _with_warning(fallback,'A cópia em DXF veio com outra unidade')
    data=document.model_dump()
    for row in (*data['entities'],*data['dimensions'],*data['leaders'],*(e for b in data['blocks'].values() for e in b['entities'])): row['id']='dwg:'+row['id']
    for entity in data['entities']:
        if entity['metadata'].get('insert_id'): entity['metadata']['insert_id']='dwg:'+entity['metadata']['insert_id']
    data.update(source_id=f'dwg:{source.name}',source_format='dwg',source_path=str(source))
    data['metadata'].update(dwg_provider='acadsharp',native_dwg=True,converted_via_dxf=True)
    notes=coverage_notes(coverage);coverage.pop('missing_blocks')
    diagnostics=fallback.diagnostics.model_copy(update={**coverage,'warnings':[*fallback.diagnostics.warnings,*notes]})
    return DWGImportResult(document=type(document).model_validate(data),diagnostics=diagnostics,xrefs=fallback.xrefs)

class ACadSharpProvider:
    """Open-source native DWG provider backed by the MIT-licensed ACadSharp bridge.

    The Core communicates with the .NET bridge only through files: a DXF copy, read by
    ezdxf, and a stable JSON contract that stays as fallback. No ACadSharp type leaks into Python/CBIM.
    """
    name='acadsharp'
    def __init__(self, *, bridge_executable:str|Path|None=None, bridge_project:str|Path|None=None, command:list[str]|None=None, timeout:float=120.0):
        env=os.getenv('CBIM_ACADSHARP_BRIDGE')
        self.bridge_executable=Path(bridge_executable or env).expanduser() if (bridge_executable or env) else None
        self.bridge_project=Path(bridge_project).expanduser() if bridge_project else None
        self.command=command
        self.timeout=timeout
    def available(self)->bool:
        if self.command: return True
        if self.bridge_executable: return self.bridge_executable.exists()
        return bool(self.bridge_project and self.bridge_project.exists() and shutil.which('dotnet'))
    def _argv(self,source:Path,target:Path,dxf:Path)->list[str]:
        if self.command:
            return [p.format(source=str(source),target=str(target),dxf=str(dxf),project=str(self.bridge_project or ''),exe=str(self.bridge_executable or '')) for p in self.command]
        if self.bridge_executable:
            return [str(self.bridge_executable),str(source),str(target),'--dxf',str(dxf)]
        if self.bridge_project and shutil.which('dotnet'):
            return ['dotnet','run','--no-launch-profile','--project',str(self.bridge_project),'--',str(source),str(target),'--dxf',str(dxf)]
        raise ACadSharpBridgeUnavailable('ACadSharp bridge is not built/available; set CBIM_ACADSHARP_BRIDGE or provide bridge_project with dotnet installed')
    def read_result(self,source:str|Path)->DWGImportResult:
        source=Path(source)
        if source.suffix.lower()!='.dwg': raise ValueError('ACadSharpProvider expects .dwg')
        if not source.exists(): raise FileNotFoundError(source)
        import tempfile
        with tempfile.TemporaryDirectory(prefix='cbim-acadsharp-') as tmp:
            target=Path(tmp)/'payload.json'; dxf=Path(tmp)/'copy.dxf'; argv=self._argv(source,target,dxf)
            proc=subprocess.run(argv,capture_output=True,text=True,check=False,timeout=self.timeout)
            if proc.returncode==2 and '--dxf' in argv:
                # Ponte de versão anterior: não conhece a cópia em DXF.
                argv=argv[:argv.index('--dxf')]; proc=subprocess.run(argv,capture_output=True,text=True,check=False,timeout=self.timeout)
            if proc.returncode!=0 or not target.exists():
                raise ACadSharpBridgeError(f"ACadSharp bridge failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
            try: payload=BridgePayload.model_validate_json(target.read_text(encoding='utf-8'))
            except Exception as exc: raise ACadSharpBridgeError(f'invalid ACadSharp bridge payload: {exc}') from exc
            fallback=self.result_from_payload(payload,source)
            if not dxf.exists():
                return _with_warning(fallback,'A cópia em DXF não foi gerada'+(f' ({proc.stderr.strip()})' if proc.stderr.strip() else ''))
            return result_from_dxf(dxf,fallback,source)
    @staticmethod
    def result_from_payload(payload:BridgePayload,source:str|Path)->DWGImportResult:
        data=payload.document.model_dump(); data['source_format']='dwg'; data['source_path']=str(source)
        _decode_texts(data['entities'])
        for block in data['blocks'].values(): _decode_texts(block['entities'])
        data['metadata']={**data.get('metadata',{}),'dwg_provider':'acadsharp','native_dwg':True,'converted_via_dxf':False}
        doc=payload.document.model_validate(data)
        diag=payload.diagnostics.model_copy(update={'provider':'acadsharp','source_path':str(source)})
        return DWGImportResult(document=doc,diagnostics=diag,xrefs=payload.xrefs)
