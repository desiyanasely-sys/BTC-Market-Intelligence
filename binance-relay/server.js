import http from "node:http";
const PORT=Number(process.env.PORT||10000),TOKEN=process.env.RELAY_TOKEN,BINANCE="https://fapi.binance.com",TIMEOUT_MS=8000;
const allowed=new Map([
 ["/fapi/v1/ticker/24hr",new Set(["symbol"])],
 ["/fapi/v1/premiumIndex",new Set(["symbol"])],
 ["/futures/data/openInterestHist",new Set(["symbol","period","limit"])],
 ["/fapi/v1/klines",new Set(["symbol","interval","limit"])]
]);
function json(res,status,body){res.writeHead(status,{"content-type":"application/json; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});res.end(JSON.stringify(body))}
function authorized(req){return !!TOKEN&&(req.headers.authorization||"")===`Bearer ${TOKEN}`}
http.createServer(async(req,res)=>{
 const url=new URL(req.url||"/","http://localhost");
 if(req.method!=="GET")return json(res,405,{error:"method_not_allowed"});
 if(url.pathname==="/health")return json(res,200,{ok:true,service:"btc-binance-relay",source:"Binance Futures"});
 if(!authorized(req))return json(res,401,{error:"unauthorized"});
 const path=url.pathname.replace(/^\/binance/,""),params=allowed.get(path);
 if(!params)return json(res,404,{error:"endpoint_not_allowed"});
 for(const k of url.searchParams.keys())if(!params.has(k))return json(res,400,{error:"query_parameter_not_allowed",key:k});
 if(url.searchParams.get("symbol")!=="BTCUSDT")return json(res,400,{error:"only_BTCUSDT_is_allowed"});
 if(path==="/futures/data/openInterestHist"&&(url.searchParams.get("period")!=="1h"||!["3","25"].includes(url.searchParams.get("limit")||"")))return json(res,400,{error:"invalid_open_interest_parameters"});
 if(path==="/fapi/v1/klines"&&(!["15m","1h"].includes(url.searchParams.get("interval")||"")||!["3","260"].includes(url.searchParams.get("limit")||"")))return json(res,400,{error:"invalid_kline_parameters"});
 const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),TIMEOUT_MS);
 try{
  const upstream=await fetch(BINANCE+path+url.search,{headers:{accept:"application/json","user-agent":"BTC-Market-Intelligence-Relay/1.0"},signal:ctrl.signal,cache:"no-store"});
  const body=await upstream.text();res.writeHead(upstream.status,{"content-type":upstream.headers.get("content-type")||"application/json","cache-control":"no-store","x-relay-upstream":"binance-futures"});res.end(body);
 }catch(e){json(res,502,{error:e?.name==="AbortError"?"binance_timeout":"binance_connection_failed",message:String(e?.message||e)})}
 finally{clearTimeout(timer)}
}).listen(PORT,"0.0.0.0",()=>console.log(`Binance relay listening on ${PORT}`));
