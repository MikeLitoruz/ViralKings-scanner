import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
let strippedPhotoToJpgFn = null;

function toArray(value){ return Array.isArray(value) ? value : []; }
function num(value){ if(value==null||value==='')return null; const n=Number(value); return Number.isFinite(n) ? n : null; }
function text(value){ return String(value??'').trim(); }
function className(value){return String(value?.className||value?.constructor?.name||'');}
function documentOfMessage(message){return message?.video||message?.document||message?.media?.document||null;}
function videoAttribute(document){return toArray(document?.attributes).find((x)=>/DocumentAttributeVideo/i.test(className(x)))||null;}
function isAnimatedDocument(document){return toArray(document?.attributes).some((x)=>/DocumentAttributeAnimated/i.test(className(x)));}
function nativeVideoInfo(message){
  const document=documentOfMessage(message);if(!document)return null;
  const video=videoAttribute(document);if(!video||isAnimatedDocument(document))return null;
  const mime=text(document.mimeType||message?.file?.mimeType||'');if(mime&&!/^video\//i.test(mime))return null;
  const fileName=toArray(document.attributes).find((x)=>/DocumentAttributeFilename/i.test(className(x)))?.fileName||message?.file?.name||'';
  return {durationSeconds:num(video.duration??message?.file?.duration),mimeType:mime||'video/mp4',fileName:text(fileName),size:num(document.size??message?.file?.size),width:num(video.w),height:num(video.h)};
}
function byteBuffer(value){
  if(Buffer.isBuffer(value))return value;
  if(value instanceof Uint8Array)return Buffer.from(value.buffer,value.byteOffset,value.byteLength);
  if(value instanceof ArrayBuffer)return Buffer.from(value);
  if(value&&value.type==='Buffer'&&Array.isArray(value.data))return Buffer.from(value.data);
  return null;
}
function embeddedTelegramThumbnail(message){
  const document=documentOfMessage(message);if(!document)return'';
  const thumbs=toArray(document.thumbs);
  const cached=thumbs.filter((x)=>/PhotoCachedSize/i.test(className(x))&&byteBuffer(x?.bytes)?.length).sort((a,b)=>(byteBuffer(b?.bytes)?.length||0)-(byteBuffer(a?.bytes)?.length||0))[0];
  if(cached){const bytes=byteBuffer(cached.bytes);return bytes?.length?`data:image/jpeg;base64,${bytes.toString('base64')}`:'';}
  const stripped=thumbs.filter((x)=>/PhotoStrippedSize/i.test(className(x))&&byteBuffer(x?.bytes)?.length).sort((a,b)=>(byteBuffer(b?.bytes)?.length||0)-(byteBuffer(a?.bytes)?.length||0))[0];
  if(!stripped)return'';
  try{
    if(!strippedPhotoToJpgFn){({strippedPhotoToJpg:strippedPhotoToJpgFn}=require('teleproto/Utils'));}
    const bytes=byteBuffer(stripped.bytes);const jpg=strippedPhotoToJpgFn(bytes);
    return jpg?.length?`data:image/jpeg;base64,${Buffer.from(jpg).toString('base64')}`:'';
  }catch{return'';}
}

function telegramThumbWeight(thumb){
  const w=num(thumb?.w),h=num(thumb?.h),size=num(thumb?.size),sizes=toArray(thumb?.sizes).map(Number).filter(Number.isFinite);
  return Math.max((w||0)*(h||0),size||0,sizes.length?Math.max(...sizes):0);
}
function bestDownloadableTelegramThumbnail(message){
  const document=documentOfMessage(message);if(!document)return null;
  return toArray(document.thumbs).filter((x)=>x?.type&&/PhotoSize(?:Progressive)?/i.test(className(x))&&!/Empty|Cached|Stripped|Path/i.test(className(x))).sort((a,b)=>telegramThumbWeight(b)-telegramThumbWeight(a))[0]||null;
}
async function preferredTelegramThumbnail(client,message){
  const best=bestDownloadableTelegramThumbnail(message);
  if(best){
    try{
      // A failed thumbnail lookup must never fall back to the full document.
      const doc=documentOfMessage(message);
      const {Api}=require('teleproto');
      const location=new Api.InputDocumentFileLocation({id:doc.id,accessHash:doc.accessHash,
        fileReference:doc.fileReference,thumbSize:String(best.type)});
      const downloaded=await client.downloadFile(location,{dcId:doc.dcId,requestTimeout:15000});
      const bytes=byteBuffer(downloaded);
      if(bytes?.length>512&&bytes.length<=2000000)return{url:`data:image/jpeg;base64,${bytes.toString('base64')}`,source:'TELEGRAM_REMOTE_PREVIEW',bytes:bytes.length};
    }catch{}
  }
  const embedded=embeddedTelegramThumbnail(message);
  return embedded?{url:embedded,source:'TELEGRAM_EMBEDDED',bytes:0}:{url:'',source:null,bytes:0};
}

export {nativeVideoInfo,preferredTelegramThumbnail};
