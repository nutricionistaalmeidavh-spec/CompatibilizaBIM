import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

// Exercise the actual offline WebGL viewer functions without a GPU.
const source=name=>readFileSync(new URL('../modules/compatibilizabim/'+name+'.py',import.meta.url),'utf8');
const vectors=source('viewer_html').match(/function normalize[^\n]+/)[0];
const geometry=source('viewer_ruler').split('RULER = r"""')[1].split('function visibleMesh')[0];
const {segments,meshGap,surface,hitTriangle}=runInNewContext(
  vectors+'\n'+geometry+'\n({segments,meshGap,surface,hitTriangle})'
);
const close=(actual,expected)=>assert.ok(Math.abs(actual-expected)<1e-9,actual+' vs '+expected);
const base=[[0,0,0],[1,0,0],[0,1,0]];

test('IFC ruler distinguishes finite axes, skew lines and parallel pipes',()=>{
 const axis=[[0,0,0],[0,0,1]];
 close(segments(axis,[[.15,0,1],[.15,0,0]]).d,.15);
 close(segments(axis,[[-1,.2,.5],[1,.2,.5]]).d,.2);
 close(segments(axis,[[0,0,2],[0,0,3]]).d,1);
});

test('IFC ruler detects penetrations, coplanar contact and finite face limits',()=>{
 close(meshGap([base],[[[.2,.2,-1],[.2,.2,1],[.4,.3,1]]]).d,0);
 close(meshGap([base],[[[.2,.2,0],[.3,.2,0],[.2,.3,0]]]).d,0);
 close(meshGap([base],[base.map(([x,y])=>[x,y,.05])]).d,.05);
 close(meshGap([base],[base.map(([x,y])=>[x+2,y,0])]).d,1);
});

test('IFC ruler limits face growth to connected coplanar triangles',()=>{
 const mesh={vertices:[0,0,0, 1,0,0, 0,1,0, 1,1,0, 0,0,1, 3,0,0, 4,0,0, 3,1,0],
             triangles:[0,1,2, 2,1,3, 0,1,4, 5,6,7]};
 assert.equal(surface(mesh,0).length,2);
 assert.equal(surface(mesh).length,4);
 assert.equal(hitTriangle([.25,.25,2],[0,0,-1],base),2);
 assert.equal(hitTriangle([2,2,2],[0,0,-1],base),null);
});
