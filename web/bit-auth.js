(function(){
 const BASE="/api/user",LEGACY_URL="https://gqkqjqjnzoxcwliokbxg.supabase.co",LEGACY_KEY="sb_publishable_4wssenlJDpWp3EgTfEm3nA_NES13D4M";
 async function request(path,method="GET",body){
  const r=await fetch(BASE+path,{method,credentials:"same-origin",cache:"no-store",headers:body?{"content-type":"application/json"}:{},body:body?JSON.stringify(body):undefined});
  let data={};try{data=await r.json()}catch{}
  if(!r.ok){const detail=data.detail?" — "+data.detail:"";const e=new Error((data.error||"Permintaan Cloudflare gagal ("+r.status+")")+detail);e.status=r.status;e.data=data;throw e}
  return data;
 }
 let legacyClientPromise=null;
 async function legacyClient(){
  if(!legacyClientPromise)legacyClientPromise=(async()=>{
   if(!window.supabase){
    await new Promise((resolve,reject)=>{const s=document.createElement("script");s.src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2";s.onload=resolve;s.onerror=()=>reject(new Error("Layanan migrasi akun lama tidak dapat dimuat."));document.head.appendChild(s)});
   }
   if(!window.supabase)throw new Error("Layanan migrasi akun lama tidak tersedia.");
   return window.supabase.createClient(LEGACY_URL,LEGACY_KEY);
  })();
  return legacyClientPromise;
 }
 async function migrateLegacy(email,password){
  const sb=await legacyClient();
  const auth=await sb.auth.signInWithPassword({email,password});
  if(auth.error)throw auth.error;
  const uid=auth.data.user.id;
  const [tr,ac,ob]=await Promise.all([
   sb.from("paper_trades").select("id,payload").eq("user_id",uid),
   sb.from("paper_trade_accounts").select("balance").eq("user_id",uid).maybeSingle(),
   sb.from("paper_observations").select("id,payload").eq("user_id",uid)
  ]);
  for(const x of [tr,ac,ob])if(x.error)throw x.error;
  let created;
  try{created=await request("/auth/signup","POST",{email,password})}
  catch(e){
   if(e.status!==409)throw e;
   created=await request("/auth/login","POST",{email,password});
  }
  await request("/portfolio/import","POST",{
   balance:Number.isFinite(Number(ac.data?.balance))?Number(ac.data.balance):10000,
   trades:(tr.data||[]).map(x=>({id:String(x.id),payload:x.payload})),
   observations:(ob.data||[]).map(x=>({id:String(x.id),payload:x.payload}))
  });
  try{await sb.auth.signOut()}catch{}
  return created.user||{email};
 }
 async function login(email,password){
  try{return await request("/auth/login","POST",{email,password})}
  catch(e){if(e.status!==401)throw e;try{return await migrateLegacy(email,password)}catch(oldError){throw new Error(oldError.message||e.message)}}
 }
 window.BITAuth={
  request,me:()=>request("/auth/me"),signup:(email,password)=>request("/auth/signup","POST",{email,password}),
  login,logout:()=>request("/auth/logout","POST",{}),getPortfolio:()=>request("/portfolio"),
  savePortfolio:data=>request("/portfolio","PUT",data),clearObservations:()=>request("/observations","DELETE")
 };
})();