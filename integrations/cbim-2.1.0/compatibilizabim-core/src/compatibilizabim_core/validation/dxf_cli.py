"""First-class, evidence-preserving DXF -> CBIM -> IFC converter.
It uses the existing deterministic DXFImporter and CBIM pipeline, not a DWG fallback.
"""
from __future__ import annotations

import argparse
import json
import sys

import ezdxf
from pathlib import Path

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.cad.dxf_coverage import coverage_notes, dxf_coverage
from compatibilizabim_core.cad.scale import parse_scale_confirmation
from compatibilizabim_core.dwg.models import DWGImportDiagnostics, DWGImportResult
from compatibilizabim_core.ifc import IFCBridge, IfcOpenShellUnavailable
from compatibilizabim_core.layers import load_office_profiles
from compatibilizabim_core.validation.cli import EXIT_IFC_WRITER_UNAVAILABLE, add_scale_arguments, add_setup_arguments, batch_exit_code, confirmed_by_name, load_setup
from compatibilizabim_core.validation.models import ValidationCase
from compatibilizabim_core.validation.runner import RealDWGValidationRunner


class NativeDXFAdapter:
    def __init__(self, *, unitless_scale_to_m: float = 1.0):
        self.reader = DXFImporter(unitless_scale_to_m=unitless_scale_to_m)

    def read_result(self, source):
        source = Path(source)
        if source.suffix.lower() != '.dxf' or not source.is_file():
            raise ValueError('A fonte deve ser um DXF local existente')
        drawing = ezdxf.readfile(source)
        document = self.reader.convert(drawing, source)
        coverage = dxf_coverage(drawing, document)
        notes = coverage_notes(coverage)
        coverage.pop('missing_blocks')
        diagnostic = DWGImportDiagnostics(
            provider='ezdxf', source_path=str(source),
            unit_name=str(document.metadata.get('unit_name') or 'Unitless'),
            version=str(document.metadata.get('dxf_version') or ''),
            unit_scale_to_m=float(document.metadata.get('scale_to_m', 1)), warnings=notes, **coverage,
        )
        return DWGImportResult(document=document, diagnostics=diagnostic)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Importa DXF real em CBIM/IFC usando ezdxf')
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--discipline', choices=['architecture', 'structure', 'hydraulic', 'fire'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--unitless-scale-to-m', type=float, default=1)
    add_scale_arguments(parser, 'UNIDADES:METROS')
    add_setup_arguments(parser, 'ARQUIVO.json')
    args = parser.parse_args(argv)
    if not args.source.is_file() or args.source.suffix.lower() != '.dxf':
        parser.error('Informe um arquivo DXF local válido')
    if args.unitless_scale_to_m <= 0:
        parser.error('O fator de escala deve ser positivo')
    if len(args.confirm_scale) > 1:
        parser.error('Informe uma medida só')
    if len(args.setup) > 1:
        parser.error('Informe um arquivo de camadas só')
    confirmation = setup = None
    if args.setup:
        try:
            setup = load_setup(args.setup[0], args.office_profiles)
        except ValueError as exc:
            parser.error(str(exc))
    if args.confirm_scale:
        try:
            confirmation = parse_scale_confirmation(args.confirm_scale[0], confirmed_by_name(args))
        except ValueError as exc:
            parser.error(str(exc))
    try:
        IFCBridge.require_available()
    except IfcOpenShellUnavailable as exc:
        print(exc, file=sys.stderr)
        return EXIT_IFC_WRITER_UNAVAILABLE
    adapter = NativeDXFAdapter(unitless_scale_to_m=args.unitless_scale_to_m)
    case = ValidationCase(
        name=f'{args.discipline}-{args.source.stem}', discipline=args.discipline,
        source_path=str(args.source), evidence_kind='real_project', resolve_xrefs=False,
        scale_confirmation=confirmation, setup=setup, ids_path=str(args.ids) if args.ids else None,
    )
    batch = RealDWGValidationRunner(
        adapter, output_dir=args.output, allow_unconfirmed_scale=args.allow_unconfirmed_scale,
        office_profiles=load_office_profiles(args.office_profiles)).run_batch([case], federate=False)
    # A single DXF cannot provide the four-discipline production evidence
    # of the native DWG pilot gate, but lack of ACadSharp is not an error here.
    batch.blockers = [
        item for item in batch.blockers
        if item not in ('native_acadsharp_execution_not_proven_for_all_cases', 'all_four_disciplines_not_validated')
    ]
    (args.output / 'validation-batch.json').write_text(
        batch.model_dump_json(indent=2, ensure_ascii=True), encoding='utf-8'
    )
    print(batch.model_dump_json(indent=2, ensure_ascii=True), flush=True)
    return batch_exit_code(batch)


if __name__ == '__main__':
    raise SystemExit(main())
