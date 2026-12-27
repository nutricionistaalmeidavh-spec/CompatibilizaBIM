import { conferirFaixas } from './limits.js';
export function calcularEscada(values = {}) {
  const i = { vaoM: 3, espessuraCM: 12, cobrimentoCM: 2, cargaPermanenteKNM2: 5, cargaAcidentalKNM2: 2.5, fckMPa: 25, fykMPa: 500, apoio: 'Biapoiada', ...values };
  conferirFaixas('escada', i);
  const pd = (i.cargaPermanenteKNM2 + i.cargaAcidentalKNM2) * 1.4; const md = i.apoio === 'Engastada-Apoiada' ? pd * i.vaoM ** 2 / 14.22 : i.apoio === 'Biengastada' ? pd * i.vaoM ** 2 / 24 : pd * i.vaoM ** 2 / 8; const p1 = i.apoio === 'Engastada-Apoiada' ? 3 / 8 * pd * i.vaoM : pd * i.vaoM / 2; const p2 = i.apoio === 'Engastada-Apoiada' ? 5 / 8 * pd * i.vaoM : pd * i.vaoM / 2; const d = i.espessuraCM - i.cobrimentoCM; const fcd = i.fckMPa / 10 / 1.4; const fyd = i.fykMPa / 10 / 1.15; const kmd = md * 100 / (100 * d ** 2 * fcd); const disc = 0.4624 - 1.088 * kmd; const xi = disc < 0 ? null : (0.68 - Math.sqrt(disc)) / 0.544; const z = xi == null ? null : d - 0.4 * xi * d; const asCalc = z == null ? null : md * 100 / (fyd * z); const rhoMin = i.fckMPa <= 25 ? 0.0015 : 0.00173; const asMin = rhoMin * 100 * i.espessuraCM;
  return { entrada: i, resultados: { pd, md, reacao1: p1, reacao2: p2, d, fcd, fyd, kmd, xi, z, asCalc, asMin, asAdotada: asCalc == null ? null : Math.max(asCalc, asMin) }, metadados: { referencia: 'Planilha_Calculo_Escada_NBR6118.xlsx', normaDeclarada: 'NBR 6118:2014' } };
}
