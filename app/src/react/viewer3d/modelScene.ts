import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import '@thatopen/fragments/inline';
import {FragmentsModels,type FragmentsModel} from '@thatopen/fragments';
import {categoryTint} from './ifcNames';

export type Group={name:string;ids:number[]};
export type Selection={localId:number;name:string;category:string;guid:string;rows:[string,string][]};
const value=(attribute:any)=>attribute&&typeof attribute==='object'&&'value' in attribute?attribute.value:undefined;
const text=(v:any)=>typeof v==='number'?v.toLocaleString('pt-BR',{maximumFractionDigits:4}):typeof v==='boolean'?(v?'sim':'não'):String(v);
const PICKED=new THREE.Color(0xff8a00);

/** Uma cena, um modelo. Desenha só quando algo muda, para o notebook não esquentar parado. */
export class ModelScene{
  private renderer:THREE.WebGLRenderer;
  private scene=new THREE.Scene();
  private camera:THREE.PerspectiveCamera;
  private controls:OrbitControls;
  private fragments:FragmentsModels;
  private model:FragmentsModel|null=null;
  private plane=new THREE.Plane(new THREE.Vector3(0,-1,0),0);
  private cutting=false;
  private resize:ResizeObserver;
  private frame=0;
  private dirty=true;
  private selected:number[]=[];
  private tints=new Map<number,THREE.Color>();
  private refreshing:Promise<void>|null=null;
  private again=false;
  frames=0;
  constructor(private host:HTMLElement,onSelect:(item:Selection|null)=>void){
    this.renderer=new THREE.WebGLRenderer({antialias:true,powerPreference:'low-power'});
    this.renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));this.renderer.localClippingEnabled=true;
    host.replaceChildren(this.renderer.domElement);
    this.scene.background=new THREE.Color(0xf4f7fa);
    this.scene.add(new THREE.HemisphereLight(0xffffff,0x8a94a0,2.2));
    const sun=new THREE.DirectionalLight(0xffffff,1.8);sun.position.set(40,80,30);this.scene.add(sun);
    this.camera=new THREE.PerspectiveCamera(50,1,.1,5000);
    this.controls=new OrbitControls(this.camera,this.renderer.domElement);
    this.controls.addEventListener('change',()=>{this.dirty=true;});
    this.controls.addEventListener('end',()=>{void this.refresh();});
    this.fragments=new FragmentsModels();
    this.fragments.settings.autoCoordinate=true;
    this.resize=new ResizeObserver(()=>this.fit());this.resize.observe(host);this.fit();
    let down=[0,0];const dom=this.renderer.domElement;
    dom.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY];});
    dom.addEventListener('pointerup',e=>{if(e.button===0&&Math.hypot(e.clientX-down[0],e.clientY-down[1])<4)void this.pick(e).then(onSelect);});
    const loop=()=>{
      this.frame=requestAnimationFrame(loop);this.controls.update();
      if(!this.dirty)return;
      this.dirty=false;this.frames++;void this.fragments.update();this.renderer.render(this.scene,this.camera);
    };
    loop();
  }
  private fit(){
    const {clientWidth:w,clientHeight:h}=this.host;if(!w||!h)return;
    this.renderer.setSize(w,h);this.camera.aspect=w/h;this.camera.updateProjectionMatrix();this.dirty=true;
  }
  async load(bytes:Uint8Array,onProgress:(p:number)=>void){
    this.model=await this.fragments.load(bytes,{modelId:'modelo',camera:this.camera,onProgress:(e:any)=>onProgress(e?.progress??0)} as any);
    this.model.getClippingPlanesEvent=()=>this.cutting?[this.plane]:[];
    this.model.onViewUpdated.add(()=>{this.dirty=true;});
    this.scene.add(this.model.object);
    this.frameAll();
    await this.refresh();
  }
  /** Pedidos seguidos viram um só, e o último estado sempre é desenhado. */
  private refresh():Promise<void>{
    if(this.refreshing){this.again=true;return this.refreshing;}
    this.refreshing=(async()=>{do{this.again=false;await this.fragments.update(true);this.dirty=true;}while(this.again);})().finally(()=>{this.refreshing=null;});
    return this.refreshing;
  }
  get heights(){const box=this.model!.box;return {min:box.min.y,max:box.max.y};}
  frameAll(box=this.model?.box){
    if(!box||box.isEmpty())return;
    const size=box.getSize(new THREE.Vector3()).length()||1,center=box.getCenter(new THREE.Vector3());
    this.camera.near=size/2000;this.camera.far=size*20;this.camera.updateProjectionMatrix();
    this.camera.position.copy(center).add(new THREE.Vector3(.55,.45,.7).normalize().multiplyScalar(size*.95));
    this.controls.target.copy(center);this.controls.update();this.dirty=true;void this.refresh();
  }
  async frameSelected(){if(this.selected.length)this.frameAll((await this.model!.getMergedBox(this.selected)).expandByScalar(.5));}
  async groups():Promise<{categories:Group[];storeys:Group[];total:number}>{
    const model=this.model!,visible=new Set(await model.getItemsIdsWithGeometry());
    const byCategory=await model.getItemsOfCategories([/.*/]);
    const categories=Object.entries(byCategory).map(([name,ids])=>({name,ids:ids.filter(i=>visible.has(i))})).filter(g=>g.ids.length).sort((a,b)=>b.ids.length-a.ids.length);
    const storeys:Group[]=[];
    const collect=(node:any,out:number[])=>{if(node.localId!=null&&visible.has(node.localId))out.push(node.localId);for(const child of node.children||[])collect(child,out);};
    const walk=(node:any)=>{
      if(node.category==='IFCBUILDINGSTOREY')for(const one of node.children||[]){const ids:number[]=[];collect(one,ids);storeys.push({name:String(one.localId),ids});}
      else for(const child of node.children||[])walk(child);
    };
    if((await model.getMaterials()).size<=1){
      for(const {name,ids} of categories){const tint=categoryTint(name);if(tint===undefined)continue;const color=new THREE.Color(tint);for(const id of ids)this.tints.set(id,color);await model.setColor(ids,color);}
      await this.refresh();
    }
    walk(await model.getSpatialStructure());
    const data=storeys.length?await model.getItemsData(storeys.map(s=>Number(s.name)),{attributesDefault:true}):[];
    storeys.forEach((s,i)=>{s.name=String(value(data[i]?.Name)||'Pavimento '+(i+1));});
    return {categories,storeys:storeys.filter(s=>s.ids.length),total:visible.size};
  }
  async show(ids:number[],visible:boolean){await this.model!.setVisible(ids,visible);await this.refresh();}
  async cut(height:number|null){this.cutting=height!==null;this.plane.constant=height??0;await this.refresh();}
  async select(ids:number[]){
    const before=this.selected;this.selected=ids;
    for(const id of before){const tint=this.tints.get(id);await(tint?this.model!.setColor([id],tint):this.model!.resetColor([id]));}
    if(ids.length)await this.model!.setColor(ids,PICKED);
    await this.refresh();
  }
  async selectGuids(guids:string[]){
    const ids=(await this.model!.getLocalIdsByGuids(guids)).filter((i):i is number=>i!==null);
    await this.select(ids);await this.frameSelected();return ids.length;
  }
  private async pick(event:PointerEvent):Promise<Selection|null>{
    if(!this.model)return null;
    const hit=await this.model.raycast({camera:this.camera,mouse:new THREE.Vector2(event.clientX,event.clientY),dom:this.renderer.domElement});
    if(!hit){await this.select([]);return null;}
    await this.select([hit.localId]);return this.describe(hit.localId);
  }
  async describe(localId:number):Promise<Selection>{
    const [data]=await this.model!.getItemsData([localId],{attributesDefault:true,relations:{IsDefinedBy:{attributes:true,relations:true},IsTypedBy:{attributes:true,relations:false},HasAssociations:{attributes:true,relations:false}} as any});
    const rows:[string,string][]=[];
    for(const set of (data.IsDefinedBy as any[])||[])for(const p of (set.HasProperties||set.Quantities||[]) as any[]){
      const found=['NominalValue','LengthValue','AreaValue','VolumeValue','CountValue','WeightValue'].map(k=>value(p[k])).find(v=>v!==undefined&&v!==null);
      if(found!==undefined)rows.push([String(value(set.Name)||'')+' · '+String(value(p.Name)||''),text(found)]);
    }
    for(const t of (data.IsTypedBy as any[])||[])rows.unshift(['Tipo',String(value(t.Name)||'')]);
    for(const m of (data.HasAssociations as any[])||[])if(value(m.Name))rows.unshift(['Material',String(value(m.Name))]);
    return {localId,name:String(value(data.Name)||'Sem nome'),category:String(value(data._category)||''),guid:String(value(data._guid)||''),rows};
  }
  async dispose(){
    cancelAnimationFrame(this.frame);this.resize.disconnect();this.controls.dispose();
    await this.fragments.dispose();this.renderer.dispose();this.renderer.forceContextLoss();this.host.replaceChildren();
  }
}
