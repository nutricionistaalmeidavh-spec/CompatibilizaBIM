/**
 * Faixa em que cada calculadora vale. Fora dela a conta é recusada, com o motivo.
 *
 * "formula" é o limite do método usado no código. "medida" só pega troca de unidade,
 * como altura em metros num campo em centímetros.
 */
const formula=(min,max,motivo)=>({min,max,motivo});
const medida=(min,max)=>({min,max,motivo:'Confira a unidade'});

const CONCRETO=formula(20,50,'As fórmulas de concreto usadas aqui valem do C20 ao C50');
const ACO_CA=formula(250,600,'O método vale para aço de concreto armado, do CA-25 ao CA-60');
const ACO_PERFIL=formula(230,450,'O método vale para aços de perfil e chapa com fy entre 230 e 450 MPa');
const CARGA_AREA=medida(0,100),CARGA_LINEAR=medida(0,1000);
const MANNING=formula(.008,.05,'A fórmula de Manning usa rugosidade entre 0,008 e 0,05');
const ESCOAMENTO=formula(.05,1,'O coeficiente de escoamento vai de 0,05 a 1');
const CHUVA=medida(5,500);

const VIGA={larguraCM:formula(12,200,'A conta é de viga com pelo menos 12 cm de largura'),alturaCM:medida(15,400),cobrimentoCM:medida(1.5,15)};
const LAJE={espessuraCM:medida(7,60),cobrimentoCM:medida(1.5,8),cargaPermanenteKNM2:CARGA_AREA,cargaAcidentalKNM2:CARGA_AREA};

export const FAIXAS={
  vigaBiapoiada:{vaoM:medida(.5,20),cargaPermanenteKNM:CARGA_LINEAR,cargaAcidentalKNM:CARGA_LINEAR,...VIGA,apoioDisponivelCM:medida(5,300),fckMPa:CONCRETO,fykMPa:ACO_CA,
    fywkMPa:ACO_CA,bitolaLongitudinalMM:medida(6.3,40),bitolaEstriboMM:medida(5,16),ramosEstribo:medida(2,12),limiteFlechaDivisor:medida(100,1000)},
  vigaFlexao:{momentoKNM:medida(.01,100000),...VIGA,fckMPa:CONCRETO,fykMPa:ACO_CA},
  lajeUmaDirecao:{vaoM:medida(.5,12),...LAJE,fckMPa:CONCRETO,fykMPa:ACO_CA},
  lajeDuasDirecoes:{vaoMenorM:medida(.5,12),vaoMaiorM:medida(.5,24),...LAJE,fckMPa:CONCRETO,fykMPa:ACO_CA},
  lajeNervurada:{vaoM:medida(1,15),espacamentoCM:formula(25,65,'Com mais de 65 cm entre eixos a mesa precisa ser calculada como laje, e isto não é feito aqui'),larguraNervuraCM:formula(5,50,'A nervura tem pelo menos 5 cm'),
    alturaCM:medida(10,80),capaCM:formula(3,20,'A capa tem pelo menos 3 cm'),cobrimentoCM:medida(1.5,8),cargaPermanenteKNM2:CARGA_AREA,cargaAcidentalKNM2:CARGA_AREA,pesoConcretoKNM3:medida(15,28),fckMPa:CONCRETO,fykMPa:ACO_CA},
  escada:{vaoM:medida(.5,12),...LAJE,fckMPa:CONCRETO,fykMPa:ACO_CA},
  pilar:{menorDimensaoCM:formula(14,300,'A conta é de pilar com pelo menos 14 cm'),maiorDimensaoCM:medida(14,1000),comprimentoFlambagemM:medida(.5,30),cargaKN:medida(1,100000),fckMPa:CONCRETO,fykMPa:ACO_CA},
  pilarAvancado:{cargaKN:medida(0,100000),momentoKNM:medida(-100000,100000),larguraCM:formula(14,300,'A conta é de pilar com pelo menos 14 cm'),alturaCM:medida(14,1000),comprimentoFlambagemM:medida(.5,30),
    moduloElasticidadeMPa:medida(5000,50000),fckMPa:CONCRETO,fykMPa:ACO_CA,cobrimentoCM:medida(1.5,15),fatorReducaoIncendio:formula(.05,1,'O fator de incêndio vai de 0,05 a 1')},
  sapata:{cargaCaracteristicaKN:medida(1,50000),tensaoAdmissivelKPa:medida(20,2000),pilarCM:medida(12,300),alturaSapataCM:medida(20,300),fckMPa:CONCRETO,fykMPa:ACO_CA},
  blocoDuasEstacas:{cargaKN:medida(1,50000),capacidadeEstacaKN:medida(1,20000),diametroEstacaCM:medida(15,200),espacamentoCM:medida(40,800),larguraPilarCM:medida(12,300),alturaBlocoCM:medida(30,500),
    cobrimentoCM:medida(3,20),fckMPa:CONCRETO,fykMPa:ACO_CA},
  capacidadeEstaca:{diametroCM:medida(15,250),comprimentoM:medida(2,80),nsptPonta:formula(3,50,'Décourt-Quaresma usa NSPT entre 3 e 50'),nsptFuste:formula(3,50,'Décourt-Quaresma usa NSPT entre 3 e 50'),
    alpha:formula(.1,1.5,'O coeficiente alfa vai de 0,1 a 1,5'),beta:formula(.1,3,'O coeficiente beta vai de 0,1 a 3')},
  muroArrimo:{alturaTotalM:formula(.5,6,'O muro de gravidade simplificado é conferido até 6 m'),alturaBaseM:medida(.1,3),larguraBaseM:medida(.3,15),larguraPonteiraM:medida(.1,5),pesoEspecificoSoloKNM3:medida(10,24),
    anguloAtritoGraus:formula(15,45,'O empuxo de Rankine é usado com ângulo de atrito entre 15° e 45°'),coesaoKPa:medida(0,100),pesoEspecificoConcretoKNM3:medida(15,28),tensaoAdmissivelKPa:medida(20,2000)},
  fundacaoIntegrada:{cargaVertical:medida(.001,100000),areaBase:medida(.05,2000),tensaoAdmissivelSolo:medida(10,5000),moduloReacao:medida(100,1000000),recalqueLimite:medida(.001,.2),momento:medida(-100000,100000)},
  reservatorio:{populacao:medida(1,100000),consumoLHabDia:medida(20,1000),diasReserva:medida(.1,30),reservaIncendioL:medida(0,5000000),alturaAguaM:formula(.2,5,'A parede é calculada como engaste na base até 5 m de água'),
    espessuraParedeCM:medida(8,100),cobrimentoCM:medida(2,10),fckMPa:CONCRETO,fykMPa:ACO_CA},
  tubulacaoAguaFria:{vazaoLS:medida(.01,50),diametroMM:formula(10,150,'A fórmula de Fair-Whipple-Hsiao é para tubo de pequeno diâmetro, de 10 a 150 mm'),comprimentoRealM:medida(0,2000),comprimentoEquivalenteM:medida(0,2000)},
  redeEsgoto:{populacao:medida(1,1000000),consumoLHabDia:medida(20,1000),coefRetorno:formula(.4,1,'O coeficiente de retorno vai de 0,4 a 1'),k1:medida(1,3),k2:medida(1,3),diametroMM:formula(100,2000,'A rede coletora é calculada a partir de 100 mm'),
    declividade:formula(.0005,.2,'A declividade vai de 0,0005 a 0,2 m/m'),manningN:MANNING},
  bombaCentrifuga:{vazaoLS:medida(.01,2000),alturaRecalqueM:medida(0,500),alturaSuccaoM:formula(-20,8,'A sucção prática não passa de 8 m'),perdaSuccaoM:medida(0,50),perdaRecalqueM:medida(0,500),
    rendimentoPct:formula(5,95,'O rendimento vai de 5% a 95%'),pressaoAtmosfericaM:medida(5,11),pressaoVaporM:medida(0,5)},
  baciaDetencao:{areaHa:formula(.01,200,'O hidrograma triangular pelo método racional é usado em bacias de até 200 ha'),coeficienteEscoamento:ESCOAMENTO,intensidadeMMH:CHUVA,tempoConcentracaoMin:medida(5,300),vazaoRestricaoLS:medida(0,1000000)},
  curvaIdf:{a:medida(50,20000),b:medida(.01,1),c:medida(0,100),d:medida(.1,2),tempoRetornoAnos:formula(1,100,'A curva é usada com retorno de 1 a 100 anos'),duracaoMin:formula(5,1440,'A curva é usada com duração de 5 a 1.440 minutos'),
    areaHa:formula(.01,200,'O método racional é usado em bacias de até 200 ha'),coeficienteEscoamento:ESCOAMENTO},
  calhasCondutores:{areaM2:medida(1,10000),intensidadeMMH:CHUVA,manningN:MANNING,declividadePct:formula(.1,10,'A calha é calculada com declividade entre 0,1% e 10%'),larguraCM:medida(5,200),alturaCM:medida(3,100),diametroMM:medida(40,600),laminaCM:medida(.5,100)},
  sarjetaBocaLobo:{vazaoLS:medida(.1,5000),declividadeLongitudinalPct:formula(.1,20,'A sarjeta é calculada com declividade entre 0,1% e 20%'),declividadeTransversalPct:formula(.5,15,'A declividade transversal vai de 0,5% a 15%'),
    larguraEspraiamentoM:medida(.1,6),manningN:MANNING,comprimentoBocaM:medida(.2,10)},
  vigaMetalica:{vaoM:medida(.5,40),cargaPermanenteKNM:CARGA_LINEAR,cargaAcidentalKNM:CARGA_LINEAR,comprimentoDestravadoM:medida(.1,40),limiteFlecha:medida(100,1000),alturaPerfilMM:medida(50,2000),larguraMesaMM:medida(30,1000),
    espessuraMesaMM:medida(2,100),espessuraAlmaMM:medida(2,100),areaCM2:medida(1,3000),inerciaCM4:medida(1,10000000),moduloResistenteCM3:medida(1,200000),moduloPlasticoCM3:medida(1,200000),raioGiroYCM:medida(.3,60),fyMPa:ACO_PERFIL},
  pilarMetalico:{cargaKN:medida(1,100000),comprimentoM:medida(.2,40),k:formula(.5,2.5,'O coeficiente K vai de 0,5 a 2,5'),areaCM2:medida(1,3000),raioGiroCM:medida(.3,60),fyMPa:ACO_PERFIL},
  ligacaoParafusada:{forcaKN:medida(.1,50000),diametroMM:formula(10,50,'A conta é de parafuso estrutural, de 10 a 50 mm'),fubMPa:formula(400,1040,'O fub de parafuso estrutural vai de 400 a 1.040 MPa'),numeroParafusos:medida(1,200),planosCorte:formula(1,2,'O parafuso tem um ou dois planos de corte'),
    espessuraChapaMM:medida(2,150),fuChapaMPa:formula(350,620,'O fu da chapa vai de 350 a 620 MPa'),distanciaBordaMM:medida(10,1000)},
  insumosConcreto:{volumeM3:medida(.001,100000),tracoAreia:medida(.3,10),tracoBrita:medida(.3,10),relacaoAguaCimento:formula(.25,1.2,'A relação água/cimento vai de 0,25 a 1,2'),massaEspecificaCimento:medida(2,3.5),
    massaEspecificaAreia:medida(1.5,3.5),massaEspecificaBrita:medida(1.5,4),massaEspecificaAgua:medida(.95,1.05)},
  detalhamentoArmadura:{comprimento:medida(.05,200),quantidadeBarras:medida(1,10000),diametroMm:medida(3,50),cobrimentoMm:medida(0,200),espacamentoEstribosMm:medida(30,1000)},
  listaAco:{quantidade:medida(1,1000000),diametroMm:medida(3,50),comprimentoM:medida(.05,200)},
  quadroFormas:{comprimento:medida(.01,1000),largura:medida(.01,1000),altura:medida(.01,1000)},
  paredeConcreto:{comprimento:medida(.1,1000),altura:medida(.1,50),espessura:medida(.05,2),fck:CONCRETO},
  protensao:{areaCabo:medida(5,100000),tensaoInicial:formula(100,1600,'A tensão inicial de cordoalha vai até 1.600 MPa'),perdasPercentual:formula(0,60,'As perdas vão de 0% a 60%')},
  alvenariaEstrutural:{comprimento:medida(.1,1000),altura:medida(.1,30),espessura:formula(.09,1,'A parede tem de 9 cm a 1 m'),cargaVertical:medida(0,1000000),resistenciaBloco:medida(10,50000)},
  elementoPremoldado:{comprimento:medida(.05,100),largura:medida(.02,20),altura:medida(.02,20),densidade:medida(5,40)},
  ancoragem:{forcaKN:medida(.001,100000),resistenciaAcoMPa:medida(100,2000),areaAcoMm2:medida(1,1000000),coeficienteSeguranca:formula(1,10,'O coeficiente de segurança vai de 1 a 10')}
};
const INTEIROS=new Set(['ramosEstribo','numeroParafusos','planosCorte','quantidade','quantidadeBarras','nsptPonta','nsptFuste']);
/** Escolhas com nome: valor desconhecido não pode virar outro por conta própria. */
const OPCOES={
  lajeUmaDirecao:{apoio:['Biapoiada','Engastada-Apoiada','Biengastada']},escada:{apoio:['Biapoiada','Engastada-Apoiada','Biengastada']},
  capacidadeEstaca:{solo:['Argila','Silte Argiloso','Silte Arenoso','Areia']},tubulacaoAguaFria:{material:['PVC','CPVC','PPR','PEX','Cobre']}
};
/** Relações entre campos que o método exige. */
const RELACOES={
  vigaBiapoiada:i=>[[i.cobrimentoCM>=.3*i.alturaCM,'O cobrimento é grande demais para a altura da viga']],
  vigaFlexao:i=>[[i.cobrimentoCM>=.3*i.alturaCM,'O cobrimento é grande demais para a altura da viga']],
  lajeUmaDirecao:i=>[[i.cobrimentoCM>=.5*i.espessuraCM,'O cobrimento é grande demais para a espessura']],
  escada:i=>[[i.cobrimentoCM>=.5*i.espessuraCM,'O cobrimento é grande demais para a espessura']],
  lajeDuasDirecoes:i=>[[i.cobrimentoCM>=.5*i.espessuraCM,'O cobrimento é grande demais para a espessura'],[i.vaoMaiorM<i.vaoMenorM,'O vão maior está menor que o vão menor'],
    [i.vaoMaiorM>2*i.vaoMenorM,'Com um vão mais de duas vezes o outro, use a laje em uma direção']],
  lajeNervurada:i=>[[i.larguraNervuraCM>=i.espacamentoCM,'A nervura não pode ser mais larga que o espaçamento'],[i.capaCM>=i.alturaCM,'A capa não pode ser maior que a altura total']],
  pilar:i=>[[i.maiorDimensaoCM<i.menorDimensaoCM,'A maior dimensão está menor que a menor'],[i.maiorDimensaoCM>5*i.menorDimensaoCM,'Com um lado maior que cinco vezes o outro, a peça é pilar-parede e pede outro cálculo'],
    [i.comprimentoFlambagemM*100*Math.sqrt(12)/i.menorDimensaoCM>200,'A esbeltez passa de 200']],
  pilarAvancado:i=>[[i.comprimentoFlambagemM*100*Math.sqrt(12)/i.alturaCM>200,'A esbeltez passa de 200']],
  blocoDuasEstacas:i=>[[i.espacamentoCM<2*i.diametroEstacaCM,'As estacas ficam a pelo menos dois diâmetros uma da outra'],[i.larguraPilarCM>=2*i.espacamentoCM,'O pilar é largo demais para o espaçamento']],
  sapata:i=>[[i.alturaSapataCM<=2.5,'A altura da sapata é pequena demais']],
  reservatorio:i=>[[i.cobrimentoCM>=.5*i.espessuraParedeCM,'O cobrimento é grande demais para a parede']],
  muroArrimo:i=>[[i.alturaBaseM>=i.alturaTotalM,'A base não pode ser mais alta que o muro'],[i.larguraPonteiraM>=i.larguraBaseM,'O fuste não pode ser mais largo que a base']],
  vigaMetalica:i=>[[2*i.espessuraMesaMM>=i.alturaPerfilMM,'As mesas não cabem na altura do perfil']],
  orcamentoCronograma:i=>(i.etapas||[]).map(e=>[!(Number.isInteger(Number(e.inicio))&&Number.isInteger(Number(e.fim))&&e.inicio>=1&&e.fim<=12&&e.fim>=e.inicio&&Number(e.valor)>=0),
    'A etapa '+(e.nome||'sem nome')+' precisa de valor e de meses entre 1 e 12, com o fim depois do início']),
  pilarMetalico:i=>[[i.k*i.comprimentoM*100/i.raioGiroCM>200,'A esbeltez passa de 200, o limite do método']]
};

export class ForaDaFaixaError extends Error{
  constructor(errors){super('Fora da faixa desta calculadora: '+errors.join('; ')+'.');this.name='ForaDaFaixaError';this.errors=errors;}
}
const texto=v=>Number(v).toLocaleString('pt-BR',{maximumFractionDigits:4});

export function faixaDe(id,campo){return FAIXAS[id]?.[campo]||null;}

/** Lança ForaDaFaixaError com tudo o que está errado. `nomes` traduz o campo para o que a tela mostra. */
export function conferirFaixas(id,entrada,nomes={}){
  const errors=[],nome=campo=>nomes[campo]||campo;
  for(const [campo,faixa] of Object.entries(FAIXAS[id]||{})){
    if(entrada[campo]===undefined||entrada[campo]===null)continue;
    const valor=typeof entrada[campo]==='string'&&!entrada[campo].trim()?NaN:Number(entrada[campo]);
    if(!Number.isFinite(valor))errors.push(nome(campo)+' precisa ser um número');
    else if(valor<faixa.min||valor>faixa.max)errors.push(nome(campo)+' = '+texto(valor)+', e a faixa é de '+texto(faixa.min)+' a '+texto(faixa.max)+'. '+faixa.motivo);
    else if(INTEIROS.has(campo)&&!Number.isInteger(valor))errors.push(nome(campo)+' precisa ser um número inteiro');
  }
  for(const [campo,opcoes] of Object.entries(OPCOES[id]||{}))
    if(entrada[campo]!==undefined&&!opcoes.includes(entrada[campo]))errors.push(nome(campo)+' = "'+entrada[campo]+'" não existe nesta calculadora. Use '+opcoes.join(', '));
  if(!errors.length)for(const [errado,motivo] of RELACOES[id]?.(entrada)||[])if(errado)errors.push(motivo);
  if(errors.length)throw new ForaDaFaixaError(errors);
}
