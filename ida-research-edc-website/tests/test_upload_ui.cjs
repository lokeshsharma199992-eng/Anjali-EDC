// Exercise document submission using in-memory files only. Run with Node 20+.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const ctx = {FormData,localStorage:{getItem:()=>null},navigator:{},document:{querySelector:()=>null}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('static/app.js','utf8').replace(/\ninit\(\);\s*$/,'\n'),ctx);
const MB = 1024*1024;
const file = new File([new Uint8Array(10*MB)], 'synthetic.pdf', {type:'application/pdf'});
const parts = [], calls = [];
let failPart = false;
ctx.api = async (path, {method,body}) => {
  assert.equal(method, 'POST');
  calls.push(path.split('/').at(-1));
  if(path.endsWith('/document-uploads'))return {ticket:'test',part_bytes:3*MB};
  if(path.endsWith('/part')) {
    if(failPart)throw new Error('upload interrupted');
    assert.equal(body.get('ticket'),'test');
    assert.equal(+body.get('index'),parts.length);
    parts.push(body.get('file').size / MB);
  }
  return {ok:true};
};
(async()=>{
  vm.runInContext('state.chunkedUploads=true',ctx);
  const upload = f=>ctx.uploadStudyDocument(7,f,'Other',()=>{});
  await upload(file);
  assert.deepEqual(parts,[3,3,3,1]);
  assert.equal(calls.at(-1),'complete');
  failPart=true;
  await assert.rejects(upload(file), /upload interrupted/);
  assert.equal(calls.at(-1),'cancel');
  await upload(file.slice(0,3*MB));
  assert.equal(calls.at(-1),'documents?document_type=Other');
  await assert.rejects(upload({size:10*MB+1}),/Maximum document size/);
  console.log('Document upload UI tests passed.');
})().catch(e=>{console.error(e);process.exit(1)});
