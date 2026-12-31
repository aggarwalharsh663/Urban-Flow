// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

const http=require('http'),fs=require('fs'),path=require('path');
const mime={'.js':'application/javascript','.html':'text/html','.css':'text/css','.woff2':'font/woff2','.png':'image/png','.jpg':'image/jpeg'};
const server=http.createServer((req,res)=>{
 const file=path.resolve(__dirname,req.url.split('?')[0].slice(1)||'index.html');
 if(!file.startsWith(__dirname+path.sep)){res.writeHead(403);return res.end()}
 fs.readFile(file,(err,data)=>{
  if(err){res.writeHead(404);return res.end()}
  res.setHeader('Content-Type',mime[path.extname(file)]||'application/octet-stream');res.end(data)
 })
});
server.listen(0,'127.0.0.1',()=>{
 const url='http://127.0.0.1:'+server.address().port+'/index.html';
 console.log('Keep this window open. Ctrl+C stops the server.',url);
 if(!process.env.VIT_NO_OPEN)require('child_process').exec('start "" '+url)
});
