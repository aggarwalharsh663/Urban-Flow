@echo off
rem Urban Flow - Adaptive Traffic Signal System
rem Copyright (c) 2026 Urban Flow. All rights reserved.
cd /d "%~dp0"
netstat -ano | findstr ":8080 " | findstr "LISTENING" >nul 2>nul
if %errorlevel%==0 (
    start "" "http://localhost:8080/"
    exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
    start "VIT Campus Sim Server" /min py -m http.server 8080 --bind 127.0.0.1
    timeout /t 1 /nobreak >nul
    start "" "http://localhost:8080/"
    exit /b 0
)
where python >nul 2>nul
if %errorlevel%==0 (
    start "VIT Campus Sim Server" /min python -m http.server 8080 --bind 127.0.0.1
    timeout /t 1 /nobreak >nul
    start "" "http://localhost:8080/"
    exit /b 0
)
where node >nul 2>nul
if %errorlevel%==0 (
    start "VIT Campus Sim Server" /min node -e "const h=require('http'),f=require('fs'),p=require('path'),m={'.html':'text/html','.js':'application/javascript','.css':'text/css','.xml':'application/xml','.json':'application/json'};h.createServer((q,s)=>{const u=(q.url||'/').split('?')[0],rp=p.normalize(u==='/'?'index.html':u.replace(/^\/+/,''));if(rp.startsWith('..')){s.writeHead(403);return s.end();}const fp=p.join(process.cwd(),rp);f.readFile(fp,(e,d)=>{if(e){s.writeHead(404);return s.end('Not found');}s.writeHead(200,{'Content-Type':m[p.extname(fp)]||'application/octet-stream'});s.end(d);});}).listen(8080,'127.0.0.1');"
    timeout /t 1 /nobreak >nul
    start "" "http://localhost:8080/"
    exit /b 0
)
echo Python or Node.js is required to serve this app over http://localhost:8080/
pause
