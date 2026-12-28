'use strict';
const fs=require('node:fs'),zlib=require('node:zlib'),path=require('node:path'),{execFileSync}=require('node:child_process');
const names=new Set(['frozen_pick_history_2026.csv','pp_graded_2026.csv']);
function readBytes(file){
 const zip=file+'.gz';
 if(names.has(path.basename(file))&&fs.existsSync(zip)){
  if(fs.existsSync(file))throw Error('Ambiguous NFL CSV: both plain and gzip exist');
  return zlib.gunzipSync(fs.readFileSync(zip));
 }
 return fs.readFileSync(file);
}
function gitBytes(commit,file){
 const exists=f=>{try{execFileSync('git',['cat-file','-e',commit+':'+f],{stdio:'ignore'});return true}catch(e){if(e.status===128||e.status===1)return false;throw e}};
 const zip=file+'.gz',packed=names.has(path.basename(file))&&exists(zip);
 if(packed&&exists(file))throw Error('Ambiguous NFL CSV in exact commit');
 const raw=execFileSync('git',['show',commit+':'+(packed?zip:file)],{maxBuffer:256*1024*1024});
 return packed?zlib.gunzipSync(raw):raw;
}
module.exports={readBytes,gitBytes};
