const NAMES:Record<string,string>={IFCWALL:'Paredes',IFCWALLSTANDARDCASE:'Paredes',IFCSLAB:'Lajes',IFCCOLUMN:'Pilares',IFCBEAM:'Vigas',IFCDOOR:'Portas',IFCWINDOW:'Janelas',IFCSTAIR:'Escadas',IFCSTAIRFLIGHT:'Lances de escada',
  IFCRAILING:'Guarda-corpos',IFCROOF:'Coberturas',IFCCOVERING:'Revestimentos',IFCFOOTING:'Sapatas e blocos',IFCPILE:'Estacas',IFCPLATE:'Chapas e painéis',IFCMEMBER:'Perfis',IFCCURTAINWALL:'Fachadas',IFCFURNISHINGELEMENT:'Mobiliário',
  IFCFURNITURE:'Mobiliário',IFCSPACE:'Ambientes',IFCOPENINGELEMENT:'Vãos',IFCSITE:'Terreno',IFCPIPESEGMENT:'Tubos',IFCPIPEFITTING:'Conexões',IFCFLOWSEGMENT:'Trechos de instalação',IFCFLOWFITTING:'Conexões',IFCFLOWTERMINAL:'Aparelhos',
  IFCSANITARYTERMINAL:'Aparelhos sanitários',IFCDISTRIBUTIONCHAMBERELEMENT:'Caixas',IFCVALVE:'Registros e válvulas',IFCTANK:'Reservatórios',IFCREINFORCINGBAR:'Armaduras',IFCBUILDINGELEMENTPROXY:'Outros elementos'};
export const categoryName=(name:string)=>NAMES[name]||name.replace(/^IFC/,'');
// Só para modelos exportados sem cor nenhuma: ajuda a distinguir a tubulação do resto.
const TINTS:[RegExp,number][]=[[/PIPE|FLOW|VALVE|TANK|PUMP/,0x1d7fd1],[/CHAMBER|WASTE|STACK/,0x8a5a2b],[/SANITARY|FURNI/,0x3aa981],[/CABLE|ELECTRIC|LIGHT|OUTLET|SWITCH/,0xe0a100],[/DUCT|AIR/,0x7a6bd1],
  [/COLUMN|BEAM|FOOTING|PILE|REINFORC/,0x8d99a8],[/SLAB|ROOF/,0xc3c9d1],[/WALL/,0xe6d9c3],[/WINDOW|CURTAIN/,0x9fd0ea],[/DOOR/,0xb58a5a]];
export const categoryTint=(name:string)=>TINTS.find(([rule])=>rule.test(name))?.[1];
