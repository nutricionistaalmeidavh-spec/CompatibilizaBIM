from __future__ import annotations
import argparse, sys
from pathlib import Path
from ..dwg import ACadSharpProvider,DWGImporter
from ..ifc import IFCBridge,IfcOpenShellUnavailable,check_backend
from ..cad.scale import ScaleConfirmation,parse_scale_confirmation
from ..layers import DrawingSetup,load_office_profiles,save_office_profile
from .models import ValidationCase,ValidationThresholds
from .runner import RealDWGValidationRunner

# Código de saída próprio: o aplicativo mostra a mensagem do stderr sem procurar relatório.
EXIT_IFC_WRITER_UNAVAILABLE=4
# O desenho foi lido, mas falta alguém confirmar uma medida; a avaliação fica em <caso>.scale.json.
EXIT_SCALE_NOT_CONFIRMED=5

def batch_exit_code(batch)->int:
    if batch.scale_pending:return EXIT_SCALE_NOT_CONFIRMED
    return 0 if batch.all_passed else 1

def confirmed_by_name(args)->str:
    name=args.scale_confirmed_by.strip()
    if not name: raise ValueError('Informe quem conferiu a medida em --scale-confirmed-by')
    return name

def add_scale_arguments(p,metavar):
    p.add_argument('--confirm-scale',action='append',default=[],metavar=metavar,help='medida conferida por uma pessoa: distância no CAD e distância real em metros')
    p.add_argument('--scale-confirmed-by',default='',help='nome de quem conferiu a medida')
    p.add_argument('--allow-unconfirmed-scale',action='store_true',help='só para teste técnico: converte sem medida conferida e reprova o relatório em scale_unconfirmed')

def add_setup_arguments(p,metavar):
    p.add_argument('--setup',action='append',default=[],metavar=metavar,help='JSON com o papel das camadas e os pavimentos confirmados por uma pessoa')
    p.add_argument('--ids',type=Path,help='requisitos do cliente em IDS; sem ele, confere os requisitos mínimos do programa')
    p.add_argument('--office-profiles',type=Path,help='pasta com os perfis de camadas dos escritórios, usados só para sugerir')

def load_setup(path,office_profiles=None)->DrawingSetup:
    try:setup=DrawingSetup.load(path)
    except OSError as exc:raise ValueError(f'Não foi possível ler {path}') from exc
    if office_profiles:save_office_profile(office_profiles,setup)
    return setup

def _ifc_backend(name:str)->str:
    try:return check_backend(name)
    except ValueError as exc:raise argparse.ArgumentTypeError(str(exc)) from exc

def parser():
    p=argparse.ArgumentParser(prog='cbim-validate-dwg',description='Validate real DWG disciplines through ACadSharp -> CBIM -> IFC and federate results.')
    for d in ('architecture','structure','hydraulic','fire'):
        p.add_argument(f'--{d}',type=Path,help=f'{d} DWG file')
    p.add_argument('--output',type=Path,default=Path('cbim-validation-output'))
    p.add_argument('--bridge-exe',type=Path);p.add_argument('--bridge-project',type=Path)
    p.add_argument('--min-import-coverage',type=float,default=.85);p.add_argument('--min-recognition-rate',type=float,default=.45);p.add_argument('--min-confidence',type=float,default=.70)
    p.add_argument('--no-xref',action='store_true');p.add_argument('--ifc-backend',type=_ifc_backend,default='ifcopenshell',help='gravador de IFC; só o ifcopenshell é aceito');p.add_argument('--project-datum-elevation-m',type=float,default=None,help='optional absolute project datum used to convert large elevation labels into local Z');p.add_argument('--quiet-progress',action='store_true',help='suppress per-stage progress/timing messages')
    add_scale_arguments(p,'DISCIPLINA=UNIDADES:METROS')
    add_setup_arguments(p,'DISCIPLINA=ARQUIVO.json')
    return p

def _scale_confirmations(args)->dict[str,ScaleConfirmation]:
    result={}
    for item in args.confirm_scale:
        discipline,separator,value=item.partition('=')
        if not separator or discipline not in ('architecture','structure','hydraulic','fire') or not getattr(args,discipline): raise ValueError('Use --confirm-scale DISCIPLINA=UNIDADES:METROS para um DWG informado')
        result[discipline]=parse_scale_confirmation(value,confirmed_by_name(args))
    return result


def _setups(args)->dict[str,DrawingSetup]:
    result={}
    for item in args.setup:
        discipline,separator,path=item.partition('=')
        if not separator or discipline not in ('architecture','structure','hydraulic','fire') or not getattr(args,discipline): raise ValueError('Use --setup DISCIPLINA=ARQUIVO.json para um DWG informado')
        result[discipline]=load_setup(path,args.office_profiles)
    return result

def _print_progress(stage,status,elapsed,detail,*,quiet=False,stream=None):
    if quiet:return
    stream=stream or sys.stderr
    if status=='start':
        print(f'[CBIM] START {stage}',file=stream,flush=True)
        return
    suffix=' '.join(f'{k}={v}' for k,v in detail.items() if v not in (None,''))
    timing=f': {elapsed:.3f}s' if isinstance(elapsed,(int,float)) else ''
    print(f'[CBIM] DONE  {stage}{timing} {suffix}'.rstrip(),file=stream,flush=True)

def main(argv=None):
    args=parser().parse_args(argv);selected=[(d,getattr(args,d)) for d in ('architecture','structure','hydraulic','fire') if getattr(args,d)]
    if not selected: parser().error('provide at least one discipline DWG')
    try:confirmations=_scale_confirmations(args);setups=_setups(args)
    except ValueError as exc:parser().error(str(exc))
    try:IFCBridge.require_available()
    except IfcOpenShellUnavailable as exc:print(exc,file=sys.stderr);return EXIT_IFC_WRITER_UNAVAILABLE
    provider=ACadSharpProvider(bridge_executable=args.bridge_exe,bridge_project=args.bridge_project)
    if not provider.available(): print('ACadSharp bridge unavailable. Build dwg-acadsharp-bridge first or pass --bridge-exe/--bridge-project.',file=sys.stderr);return 3
    importer=DWGImporter(provider);thresholds=ValidationThresholds(min_import_coverage=args.min_import_coverage,min_recognition_rate=args.min_recognition_rate,min_mean_confidence=args.min_confidence,require_scale_confirmation=True);cases=[]
    for d,path in selected:
        if not path.exists(): print(f'missing: {path}',file=sys.stderr);return 2
        cases.append(ValidationCase(name=f'{d}-{path.stem}',discipline=d,source_path=str(path),evidence_kind='real_project',thresholds=thresholds,resolve_xrefs=not args.no_xref,scale_confirmation=confirmations.get(d),setup=setups.get(d),ids_path=str(args.ids) if args.ids else None))
    def progress(stage,status,elapsed,detail):
        _print_progress(stage,status,elapsed,detail,quiet=args.quiet_progress)
    batch=RealDWGValidationRunner(importer,output_dir=args.output,progress=progress,project_datum_elevation_m=args.project_datum_elevation_m,allow_unconfirmed_scale=args.allow_unconfirmed_scale,office_profiles=load_office_profiles(args.office_profiles)).run_batch(cases,federate=True)
    print(batch.model_dump_json(indent=2,ensure_ascii=True));return batch_exit_code(batch)

if __name__=='__main__':raise SystemExit(main())
