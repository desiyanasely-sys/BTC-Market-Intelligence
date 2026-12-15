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
   if(!data?.user?.id||!Number.isFinite(balance)||balance<0||!Array.isArray(data?.trades)||!Array.isArray(data?.observations))throw new Error("Snapshot akun Cloudflare tidak lengkap; saldo tidak boleh diganti dengan nilai awal.");
   return Object.freeze({...data,account:{...data.account,balance}});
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
  getPortfolio:async()=>{const d=await bootstrap(true);return {ok:true,account:d.account,trades:d.trades,observations:d.observations}},
  savePortfolio:data=>request("/portfolio","PUT",data),
  mutatePortfolio:data=>request("/portfolio/mutation","POST",data),
  clearObservations:()=>request("/observations","DELETE")
 });
})();