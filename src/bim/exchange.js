// Regras da tela "Revit e Navisworks". Sem React, para testar direto.

/** Coordenada de topografia vem com vírgula ou com ponto decimal. "208188.493" não pode virar 208 milhões. */
export function coordinate(text) {
  let v = String(text ?? '').trim().replace(/\s/g, '');
  if (v === '') return null;
  if (v.includes(',')) v = v.replace(/\./g, '').replace(',', '.');
  else if ((v.match(/\./g) ?? []).length > 1) v = v.replace(/\./g, '');
  return /^[-+]?\d+(\.\d+)?$/.test(v) ? Number(v) : NaN;
}

const point = () => ({ x: '', y: '', easting: '', northing: '' });
export const initialPosition = (inspection) => ({
  crs: inspection?.crs ?? '', mode: 'two_points', first: point(), second: point(), angle: '', height: '', datum: '',
  // Só marcada quando a pessoa precisa: malha longe da origem não abre direito no Revit.
  recenter: Boolean(inspection?.checks.some((c) => c.name === 'Distância da origem' && c.status === 'problem')), replace: false,
});

/** Devolve {value} pronto para o motor, ou {error} com a primeira coisa que falta. */
export function positionRequest(state, inspection) {
  let error = null;
  const need = (text, name, low, high) => {
    const v = coordinate(text);
    if (v === null || !Number.isFinite(v)) error ??= `Preencha "${name}" com um número.`;
    else if (v < low || v > high) error ??= `"${name}" fica entre ${low.toLocaleString('pt-BR')} e ${high.toLocaleString('pt-BR')}.`;
    return v;
  };
  const read = (p, which) => {
    const first = { x: need(p.x, `X no projeto, ${which}`, -1e8, 1e8), y: need(p.y, `Y no projeto, ${which}`, -1e8, 1e8) };
    const e = coordinate(p.easting), n = coordinate(p.northing);
    if (e > 900_000 && n >= 100_000 && n <= 900_000) error ??= `E e N estão trocados no ${which}.`;
    return { ...first, easting: need(p.easting, `E no mapa, ${which}`, 100_000, 900_000), northing: need(p.northing, `N no mapa, ${which}`, 0, 10_000_000) };
  };
  if (!state.crs) error ??= 'Escolha o fuso do levantamento.';
  const value = {
    crs: state.crs, mode: state.mode, first: read(state.first, state.mode === 'angle' ? 'ponto conhecido' : 'ponto 1'),
    ...(state.mode === 'angle' ? { angle_deg: need(state.angle, 'Ângulo', -360, 360) } : { second: read(state.second, 'ponto 2') }),
    height_m: String(state.height).trim() === '' ? 0 : need(state.height, 'Altitude do nível zero', -500, 9000),
    vertical_datum: state.datum.trim(), recenter: state.recenter, replace: state.replace,
  };
  if (inspection?.crs && !state.replace) error ??= 'Este IFC já tem posição no mapa. Marque "Trocar a posição que já existe" para gravar outra.';
  return error ? { error } : { value };
}

export const statusName = { ok: 'Certo', attention: 'Conferir', problem: 'Corrigir' };
