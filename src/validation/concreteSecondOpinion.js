// Seções de concreto que a segunda conta (structuralcodes, Eurocode 2) consegue refazer.
// Só leva o que a calculadora já calculou; nenhum valor é ajustado aqui.
const flexao = (i, r, extra) => ({ kind: 'flexure', fck: Number(i.fckMPa), fyk: Number(i.fykMPa), ...extra, steel_cm2: r ?? null });
const faixa = (i, r, momento, altura, label) => flexao(i, r.asCalc, { id: label, label, width_cm: 100, height_cm: Number(altura), depth_cm: r.d, action: momento });

const CASOS = {
  vigaFlexao: ({ resultados: r }, i) => [flexao(i, r.asCalc, { id: 'viga', label: 'Armadura de flexão', width_cm: Number(i.larguraCM), height_cm: Number(i.alturaCM), depth_cm: r.d, action: r.md })],
  vigaBiapoiada: (s) => { const i = s.entrada; return [flexao(i, s.flexao.asCalc, { id: 'viga', label: 'Armadura de flexão no meio do vão', width_cm: i.larguraCM, height_cm: i.alturaCM, depth_cm: s.esforcos.d, action: s.esforcos.momento })]; },
  lajeUmaDirecao: ({ resultados: r }, i) => [faixa(i, r, r.md, i.espessuraCM, 'Armadura por metro')],
  lajeDuasDirecoes: ({ resultados: r }, i) => [faixa(i, r.x, r.mdx, i.espessuraCM, 'Armadura por metro, vão menor'), faixa(i, r.y, r.mdy, i.espessuraCM, 'Armadura por metro, vão maior')],
  escada: ({ resultados: r }, i) => [faixa(i, r, r.md, i.espessuraCM, 'Armadura por metro')],
  sapata: ({ resultados: r }, i) => [faixa(i, r, r.md, i.alturaSapataCM, 'Armadura por metro')],
  reservatorio: ({ resultados: r }, i) => [flexao(i, r.asCalcCM2M, { id: 'parede', label: 'Armadura por metro de parede', width_cm: 100, height_cm: Number(i.espessuraParedeCM), depth_cm: Number(i.espessuraParedeCM) - Number(i.cobrimentoCM), action: r.momentoKNMM })],
  lajeNervurada: ({ resultados: r }, i) => [flexao(i, r.asCalcCM2, { id: 'nervura', label: 'Armadura por nervura, com a seção T', width_cm: Number(i.espacamentoCM), height_cm: Number(i.alturaCM), depth_cm: r.alturaUtilCM, web_cm: Number(i.larguraNervuraCM), flange_cm: Number(i.capaCM), action: r.momentoKNM })],
  pilar: ({ resultados: r }, i) => [{ kind: 'axial', id: 'pilar', label: 'Armadura para compressão centrada', width_cm: Number(i.menorDimensaoCM), height_cm: Number(i.maiorDimensaoCM), fck: Number(i.fckMPa), fyk: Number(i.fykMPa), action: r.nd, steel_cm2: r.asCalc }],
};
export const CALCULADORAS_COM_SEGUNDA_CONTA = Object.freeze(Object.keys(CASOS));

export function casosDeConcreto(calculadora, saida) {
  const casos = CASOS[calculadora]?.(saida, saida?.entrada ?? {}) ?? [];
  // A tela não mostra todas as entradas; a calculadora devolve as que usou.
  return casos.map((c) => { if (Object.values(c).some((v) => typeof v === 'number' && !Number.isFinite(v))) throw new Error('A calculadora não devolveu todos os valores para a segunda conta.'); return c; });
}
const cm2 = (v) => (v === null || v === undefined ? 'não resolve' : v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' cm²');
export function linhasDaSegundaConta(respostas) {
  return respostas.map((r) => ({ id: r.id, label: r.label, calculadora: cm2(r.calculator_cm2), segunda: cm2(r.second_cm2), status: r.status, texto: r.text,
    diferenca: r.difference_percent === null ? '–' : (r.difference_percent > 0 ? '+' : '') + r.difference_percent.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + '%' }));
}
