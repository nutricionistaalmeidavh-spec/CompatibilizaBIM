// Segunda conta do pórtico do IFC, com o módulo de pórtico espacial do próprio programa.
import { analisarPorticoEspacial3D } from './portal3d.js';

export const LIMITE_NOS_CONFERENCIA = 400;
const TODOS = ['ux', 'uy', 'uz', 'rx', 'ry', 'rz'];

/** O modelo já vem em kN e m, com Y para cima, que é a direção de carga deste módulo. */
export function modeloDaCombinacao(linear, nome) {
  const caso = linear.combinations[nome];
  if (!caso) throw new Error('Combinação desconhecida: ' + nome);
  return {
    nos: linear.nodes.map(({ id, x, y, z, support }) => {
      const [fx, fy, fz] = caso.nodes[id] ?? [0, 0, 0];
      const presos = support === 'fixed' ? TODOS : support === 'pinned' ? TODOS.slice(0, 3) : [];
      return { id, x, y, z, loads: { fx, fy, fz }, supports: Object.fromEntries(presos.map((grau) => [grau, true])) };
    }),
    elementos: linear.elements.map((barra) => ({ ...barra, memberLoads: caso.members[barra.id] ? [{ kind: 'distribuida', value: caso.members[barra.id] }] : [] })),
  };
}

/** Compara o maior deslocamento nó a nó. `deslocamentos` vem em mm e nos eixos do IFC. */
export function conferirPortico(linear, nome, deslocamentos) {
  if (linear.nodes.length > LIMITE_NOS_CONFERENCIA) return { nome, pulada: `mais de ${LIMITE_NOS_CONFERENCIA} nós` };
  const { displacement } = analisarPorticoEspacial3D(modeloDaCombinacao(linear, nome));
  let maior = 0, diferenca = 0, no = null;
  for (const { id } of linear.nodes) {
    const proprio = [displacement[id].ux, -displacement[id].uz, displacement[id].uy].map((v) => v * 1000), outro = deslocamentos[id];
    maior = Math.max(maior, Math.hypot(...proprio));
    const distancia = Math.hypot(...proprio.map((v, i) => v - outro[i]));
    if (distancia > diferenca) { diferenca = distancia; no = id; }
  }
  return { nome, maior_mm: maior, diferenca_mm: diferenca, no, relativa: maior ? diferenca / maior : 0 };
}
