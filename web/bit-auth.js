(function(){
 "use strict";
 const BASE="/api/user";
 let bootstrapFlight=null;
 async function request(path,method="GET",body){
  const response=await fetch(BASE+path,{method,credentials:"same-origin",cache:"no-store",headers:body?{"content-type":"application/json"}:{},body:body?JSON.stringify(body):undefined});
  let data={};try{data=await response.json()}catch{}
  if(!response.ok){const error=new Error((data.error||"Cloudflare request failed ("+response.status+")")+(data.detail?" — "+data.detail:""));error.status=response.status;error.data=data;throw error}
  return data;
 }
 async function bootstrap(force=false){
  if(!force&&bootstrapFlight)return bootstrapFlight;
  bootstrapFlight=request("/bootstrap").then(data=>{
   const balance=Number(data?.account?.balance);
   const version=Number(data?.account?.version);
   if(!data?.user?.id||!Number.isFinite(balance)||balance<0||!Number.isSafeInteger(version)||version<0||!Array.isArray(data?.trades))throw new Error("Snapshot Portofolio Manual Cloudflare tidak lengkap; saldo awal tidak akan dibuat di browser.");
   return Object.freeze({...data,account:{...data.account,balance,version}});
  }).finally(()=>{bootstrapFlight=null});
  return bootstrapFlight;
 }
 async function login(email,password){bootstrapFlight=null;return request("/auth/login","POST",{email,password})}
 async function signup(email,password){bootstrapFlight=null;return request("/auth/signup","POST",{email,password})}
 async function logout(){bootstrapFlight=null;return request("/auth/logout","POST",{})}
 window.BITAuth=Object.freeze({
  request,bootstrap, getBootstrap:bootstrap,
  me:()=>request("/auth/me"),
  login,signup,logout,
  getPortfolio:async()=>{const d=await bootstrap(true);return {ok:true,account:d.account,trades:d.trades,ledger:d.ledger||[]}},
  mutatePortfolio:data=>request("/portfolio/mutation","POST",data)
 });
})();