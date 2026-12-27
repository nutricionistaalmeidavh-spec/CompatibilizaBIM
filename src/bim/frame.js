// Regras da tela do pórtico a partir do IFC. Sem React, para testar direto.
const number = (text) => { const v = String(text ?? '').trim().replace(/\.(?=\d{3}(\D|$))/g, '').replace(',', '.'); return v === '' ? null : Number(v); };
export const format = (v, digits = 2) => Number(v).toLocaleString('pt-BR', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const order = (a, b) => Number(a.slice(1)) - Number(b.slice(1));

/** fck que aparece no nome do material do IFC. É só sugestão. */
export function fckFromMaterials(frame, kind) {
  const found = new Map();
  for (const bar of Object.values(frame.bars)) {
    if (bar.kind !== kind) continue;
    const value = Number(/(?:\bC|fck\s*=?\s*)(\d{2,3})\b/i.exec(bar.material)?.[1]);
    if (value >= 20 && value <= 90) found.set(value, (found.get(value) ?? 0) + 1);
  }
  return [...found].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}

export function initialFrame(frame, previous) {
  const saved = previous?.request;
  const text = (v) => (v || v === 0 ? String(v).replace('.', ',') : '');
  const material = (kind, group) => {
    const old = saved?.[group];
    return { kind: old?.kind ?? 'concrete', fck: text(old ? old.fck : fckFromMaterials(frame, kind)), E: text(old?.E ? old.E / 1e6 : ''), density: text(old?.density) };
  };
  const withSlab = new Set(Object.values(frame.panels).filter((p) => p.slab_cover > 0).map((p) => p.level));
  return {
    supports: saved?.supports ?? Object.fromEntries(frame.suggested_supports.map((n) => [n, 'fixed'])),
    // Confirmação antiga não vale: a pessoa confere de novo a cada vez que abre.
    supportsConfirmed: false, loadsConfirmed: false, confirmedBy: saved?.confirmed_by ?? '',
    columns: material('column', 'columns'), beams: material('beam', 'beams'),
    columnStiffness: text(saved?.column_stiffness ?? .8), beamStiffness: text(saved?.beam_stiffness ?? .4),
    selfWeight: saved?.self_weight ?? true,
    levels: Object.fromEntries(Object.keys(frame.levels).map((id) => [id, Object.fromEntries(['permanent', 'variable', 'side_x', 'side_y'].map((k) => [k, text(saved?.levels?.[id]?.[k] || '')]))])),
    lines: Object.entries(saved?.lines ?? {}).map(([bar, l]) => ({ bar, permanent: text(l.permanent), variable: text(l.variable) })),
    voids: saved?.voids ?? Object.values(frame.panels).filter((p) => withSlab.has(p.level) && p.slab_cover < .5).map((p) => p.id),
    excluded: saved?.excluded ?? [],
    gammaG: text(saved?.gamma_g ?? 1.4), gammaQ: text(saved?.gamma_q ?? 1.4), gammaH: text(saved?.gamma_h ?? 1.4),
  };
}

/** Devolve {value} pronto para o motor, ou {error} com a primeira coisa que falta. */
export function frameRequest(state) {
  let error = null;
  const need = (text, name, optional) => {
    const v = number(text);
    if (v === null && optional) return undefined;
    if (!Number.isFinite(v) || v === null) { error ??= `Preencha "${name}" com um número.`; return undefined; }
    return v;
  };
  const material = (m, name) => ({
    kind: m.kind,
    ...(m.kind === 'concrete' ? { fck: need(m.fck, `fck ${name}`) } : {}),
    ...(m.kind === 'custom' ? { E: (need(m.E, `módulo de elasticidade ${name}`) ?? 0) * 1e6, density: need(m.density, `peso específico ${name}`) } : {}),
  });
  const levels = {};
  for (const [id, load] of Object.entries(state.levels)) {
    const values = Object.fromEntries(Object.entries(load).map(([k, v]) => [k, need(v, 'carga do pavimento', true)]).filter(([, v]) => v));
    if (Object.keys(values).length) levels[id] = values;
  }
  const lines = {};
  for (const l of state.lines) {
    if (!l.bar) continue;
    if (lines[l.bar]) { error ??= `A viga ${l.bar} aparece duas vezes nas cargas por metro.`; continue; }
    lines[l.bar] = { permanent: need(l.permanent, `carga em ${l.bar}`, true) ?? 0, variable: need(l.variable, `carga em ${l.bar}`, true) ?? 0 };
  }
  const value = {
    supports: Object.fromEntries(Object.entries(state.supports).filter(([, k]) => k)),
    supports_confirmed: state.supportsConfirmed, loads_confirmed: state.loadsConfirmed, confirmed_by: state.confirmedBy.trim(),
    columns: material(state.columns, 'dos pilares'), beams: material(state.beams, 'das vigas'),
    column_stiffness: need(state.columnStiffness, 'rigidez dos pilares'), beam_stiffness: need(state.beamStiffness, 'rigidez das vigas'),
    self_weight: state.selfWeight, levels, lines, voids: state.voids, excluded: state.excluded,
    gamma_g: need(state.gammaG, 'coeficiente das cargas permanentes'), gamma_q: need(state.gammaQ, 'coeficiente das variáveis'), gamma_h: need(state.gammaH, 'coeficiente das horizontais'),
  };
  return error ? { error } : { value };
}

/** Vista isométrica. Com `moves` (mm), devolve também a forma deslocada, ampliada para aparecer. */
export function frameShape(frame, moves, size = 640) {
  const flat = (p) => [(p[0] - p[1]) * Math.cos(Math.PI / 6), -(p[0] + p[1]) * Math.sin(Math.PI / 6) - p[2]];
  const nodes = Object.values(frame.nodes);
  let biggest = 0;
  if (moves) for (const v of Object.values(moves)) biggest = Math.max(biggest, Math.hypot(...v));
  const base = Object.fromEntries(nodes.map((n) => [n.id, flat([n.x, n.y, n.z])]));
  const span = (list) => [Math.min(...list), Math.max(...list)];
  const [x0, x1] = span(Object.values(base).map((p) => p[0])), [y0, y1] = span(Object.values(base).map((p) => p[1]));
  const scale = size / Math.max(x1 - x0, y1 - y0, .1);
  const amplify = biggest ? (.05 * Math.max(x1 - x0, y1 - y0)) / (biggest / 1000) : 0;
  const put = ([x, y]) => [(x - x0) * scale, (y - y0) * scale];
  const at = Object.fromEntries(Object.entries(base).map(([k, p]) => [k, put(p)]));
  const moved = biggest ? Object.fromEntries(nodes.map((n) => { const d = moves[n.id] ?? [0, 0, 0]; return [n.id, put(flat([n.x, n.y, n.z].map((v, i) => v + (d[i] / 1000) * amplify)))]; })) : null;
  return {
    width: (x1 - x0) * scale, height: (y1 - y0) * scale, amplify, at,
    members: Object.values(frame.members).map((m) => ({ id: m.id, bar: m.bar, kind: frame.bars[m.bar].kind, a: at[m.i], b: at[m.j], ...(moved ? { ma: moved[m.i], mb: moved[m.j] } : {}) })),
  };
}

export const levelName = (level) => (level.name ? level.name + ' · ' : '') + format(level.z) + ' m';
export const barName = (bar) => `${bar.id} · ${bar.name} · ${bar.section}${bar.storey ? ' · ' + bar.storey : ''}`;

export function levelHints(frame) {
  return Object.fromEntries(Object.keys(frame.levels).map((id) => {
    const panels = Object.values(frame.panels).filter((p) => p.level === id), thick = panels.map((p) => p.slab_thickness_m).filter(Boolean);
    const area = panels.reduce((s, p) => s + p.area, 0);
    if (!panels.length) return [id, 'As vigas não fecham painel de laje aqui.'];
    return [id, `${panels.length} painel(éis), ${format(area, 1)} m²` + (thick.length ? `. Laje de ${format(Math.min(...thick) * 100, 0)} cm no IFC: só ela pesa ${format(Math.min(...thick) * 25, 1)} kN/m².` : '. Sem laje no IFC.')];
  }));
}

export function frameTables(result) {
  const v3 = (v) => v.map((n) => format(Math.abs(n) < .005 ? 0 : n)).join(' / ');
  return [
    { title: 'Equilíbrio e deslocamento', columns: ['Combinação', 'Conta', 'Soma das cargas X / Y / Z (kN)', 'Soma das reações X / Y / Z (kN)', 'Deslocamento horizontal (mm)', 'Com 2ª ordem (mm)', 'Aumento', 'Carga até perder a estabilidade'],
      rows: result.combinations.map((c) => [c.name, c.formula, v3(c.balance.loads), v3(c.balance.reactions), format(c.top_displacement_mm), format(c.second_order_mm),
        c.growth ? format((c.growth - 1) * 100, 1) + '%' : '–', c.stability_factor ? format(c.stability_factor, 1) + ' ×' : '–']) },
    { title: 'Cargas que entraram', columns: ['Carga', 'Caso', 'Total (kN)'], rows: result.load_summary.map((l) => [l.name, { G: 'Permanente', Q: 'Variável', HX: 'Horizontal X', HY: 'Horizontal Y' }[l.case], format(l.total, 1)]) },
    { title: 'Maior esforço em cada barra, com 2ª ordem', columns: ['Barra', 'Combinação', 'Normal (kN, compressão +)', 'Cortante (kN)', 'Momento (kN·m)', 'Momento lateral (kN·m)'],
      rows: [...result.forces].sort((a, b) => (a.bar[0] === b.bar[0] ? order(a.bar, b.bar) : a.bar < b.bar ? -1 : 1)).map((f) => [f.bar, f.combination, format(f.axial, 1), format(f.shear, 1), format(f.moment, 1), format(f.moment_side, 1)]) },
  ];
}
export function reactionTable(result, name) {
  const c = result.combinations.find((x) => x.name === name);
  return { title: `Reações nos apoios, ${name}, com 2ª ordem`, columns: ['Apoio', 'Fx (kN)', 'Fy (kN)', 'Fz (kN)', 'Mx (kN·m)', 'My (kN·m)', 'Mz (kN·m)'], rows: Object.entries(c.reactions).map(([n, v]) => [n, ...v.map((x) => format(Math.abs(x) < .005 ? 0 : x))]) };
}
/** Frase da segunda conta, feita pelo pórtico do próprio programa. */
export function checkText(checks) {
  const done = checks.filter((c) => !c.pulada && !c.erro);
  if (!done.length) return { ok: null, text: `Segunda conta não feita: ${checks[0]?.pulada ?? checks[0]?.erro ?? 'sem combinações'}.` };
  const worst = done.reduce((a, b) => (b.relativa > a.relativa ? b : a)), ok = worst.relativa <= .01;
  return { ok, text: ok ? `Segunda conta: o pórtico do próprio programa chegou aos mesmos deslocamentos em ${done.length} combinações (maior diferença de ${format(worst.diferenca_mm, 3)} mm).`
    : `Atenção: o pórtico do próprio programa discorda em ${format(worst.relativa * 100, 1)}% na combinação ${worst.nome}, no nó ${worst.no}. Não use o resultado antes de entender a diferença.` };
}
