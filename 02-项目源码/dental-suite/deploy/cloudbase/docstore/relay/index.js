const cloud = require('@cloudbase/node-sdk')
const crypto = require('node:crypto')
const zlib = require('node:zlib')
const fs = require('node:fs')
const env = 'cloud1-d6gjt4al6ff038652'
const db = cloud.init({env}).database()
const col = db.collection('yunqi_course_state')
const key = crypto.scryptSync(process.env.SUITE_PASSWORD, 'yunqi-course:' + env, 32)
function seal(id, raw) {
  const iv = crypto.randomBytes(12), cipher = crypto.createCipheriv('aes-256-gcm', key, iv)
  cipher.setAAD(Buffer.from(id))
  const payload = Buffer.concat([cipher.update(zlib.deflateSync(raw)),cipher.final()])
  return Buffer.concat([iv,cipher.getAuthTag(),payload]).toString('base64')
}
function unseal(id, value) {
  const raw = Buffer.from(value,'base64'), cipher = crypto.createDecipheriv('aes-256-gcm',key,raw.subarray(0,12))
  cipher.setAAD(Buffer.from(id)); cipher.setAuthTag(raw.subarray(12,28))
  return zlib.inflateSync(Buffer.concat([cipher.update(raw.subarray(28)),cipher.final()]))
}
async function read(id) {
  const r=await col.where({_id:id}).limit(1).get()
  return r.data[0]
}
async function run(q) {
  if(q.op==='read') {
    let h=await read('head')
    if(!h) {
      try { await col.add({_id:'head',revision:0,value:seal('head:0',Buffer.from('{}'))}) }
      catch(e) { if(!await read('head')) throw e }
      h=await read('head')
    }
    return {revision:h.revision,manifest:JSON.parse(unseal('head:'+h.revision,h.value))}
  }
  if(q.op==='get') {
    const result={}
    for(const id of q.ids) result[id]=unseal(id,(await read(id)).value).toString('base64')
    return result
  }
  if(q.op!=='commit' && q.op!=='put') throw Error('unknown operation')
  for(const [id,b64] of Object.entries(q.blocks)) {
    const buf=Buffer.from(b64,'base64')
    if(crypto.createHash('sha256').update(buf).digest('hex')!==id) throw Error('invalid block')
    await col.doc(id).set({value:seal(id,buf)})
  }
  if(q.op==='put') return true;
  const rev=q.revision+1
  const result=await col.where({_id:'head',revision:q.revision}).update({revision:rev,value:seal('head:'+rev,Buffer.from(JSON.stringify(q.manifest)))})
  if(result.updated!==1) throw Error('revision conflict')
  return rev
}
exports.main=async function(event) {
 const headers=event.headers||{}, token=headers['x-yunqi-key']||headers['X-Yunqi-Key']||'';
 if(typeof token!=='string'||!crypto.timingSafeEqual(crypto.createHash('sha256').update(token).digest(),crypto.createHash('sha256').update(process.env.RELAY_KEY).digest())) return {statusCode:403,body:'Forbidden'};
 try {
   const body=event.isBase64Encoded?Buffer.from(event.body,'base64').toString():event.body;
   const result=await run(typeof body==='string'?JSON.parse(body):body);
   return {statusCode:200,headers:{'content-type':'application/json'},body:JSON.stringify(result)};
 } catch(e){return {statusCode:503,body:JSON.stringify({error:String(e.code||e.name).slice(0,64)})};}
};