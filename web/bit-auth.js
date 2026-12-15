(function(){
 const BASE="/api/user";
 async function request(path,method="GET",body){
  const r=await fetch(BASE+path,{method,credentials:"same-origin",cache:"no-store",headers:body?{"content-type":"application/json"}:{},body:body?JSON.stringify(body):undefined});
  let data={};try{data=await r.json()}catch{}
  if(!r.ok){const detail=data.detail?" — "+data.detail:"";const e=new Error((data.error||"Permintaan Cloudflare gagal ("+r.status+")")+detail);e.status=r.status;e.data=data;throw e}
  return data;
 }
 async function login(email,password){return request("/auth/login","POST",{email,password})}
 window.BITAuth={
  request,me:()=>request("/auth/me"),signup:(email,password)=>request("/auth/signup","POST",{email,password}),
  login,logout:()=>request("/auth/logout","POST",{}),getPortfolio:()=>request("/portfolio"),getBootstrap:()=>request("/bootstrap"),
  savePortfolio:data=>request("/portfolio","PUT",data),mutatePortfolio:data=>request("/portfolio/mutation","POST",data),clearObservations:()=>request("/observations","DELETE")
 };
})();