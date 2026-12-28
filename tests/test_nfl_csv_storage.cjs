'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os'),zlib=require('node:zlib'),{execFileSync}=require('node:child_process');
const {readBytes,gitBytes}=require('../scripts/nfl_csv_storage.cjs');
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'nfl-storage-')),prior=process.cwd();
try{
 process.chdir(tmp);
 const file='pp_graded_2026.csv',zip=file+'.gz',raw=Buffer.from('player,market,actual\r\nA,REC_YDS,17\r\n');
 const git=(...args)=>execFileSync('git',args,{stdio:['ignore','pipe','pipe']}).toString().trim();
 git('init','-q');git('config','core.autocrlf','false');git('config','user.email','nfl-storage-test@example.invalid');git('config','user.name','NFL storage fixture');
 fs.writeFileSync(file,raw);git('add',file);git('commit','-qm','plain');const plain=git('rev-parse','HEAD');
 assert.deepEqual(readBytes(file),raw);assert.deepEqual(gitBytes(plain,file),raw);
 fs.writeFileSync(zip,zlib.gzipSync(raw));assert.throws(()=>readBytes(file),/Ambiguous/);
 fs.unlinkSync(file);git('add','-A');git('commit','-qm','gzip');const compressed=git('rev-parse','HEAD');
 assert.deepEqual(readBytes(file),raw);assert.deepEqual(gitBytes(compressed,file),raw);assert.deepEqual(gitBytes(plain,file),raw);
 fs.writeFileSync(file,raw);git('add',file);git('commit','-qm','dual');assert.throws(()=>gitBytes(git('rev-parse','HEAD'),file),/Ambiguous/);
 fs.unlinkSync(file);fs.writeFileSync(zip,Buffer.from('corrupt'));assert.throws(()=>readBytes(file));
 console.log('PASS raw/gzip equivalence, exact historical commits, dual and corrupt rejection');
}finally{process.chdir(prior);fs.rmSync(tmp,{recursive:true,force:true});}

