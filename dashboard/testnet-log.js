let logTimer=null,logRequest=0,logPaused=false;
const logLabels={running:'running',exited:'stopped',created:'not started yet',restarting:'restarting',active:'active',inactive:'inactive',unknown:'Status unknown'};
async function refreshMinerLog(){
 clearTimeout(logTimer);
 if(logPaused||document.hidden)return;
 const sequence=++logRequest,source=$('log-source').value;
 try{
  const response=await fetch('/api/testnet-log?source='+encodeURIComponent(source),{cache:'no-store',signal:AbortSignal.timeout(20000)});
  if(!response.ok)throw Error('Log connection interrupted');
  const data=await response.json();
  if(sequence!==logRequest||logPaused)return;
  if(data.network!=='testnet'||data.genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'||data.source!==source)throw Error('Testnet log source unconfirmed');
  if(!data.available)throw Error(data.error||'Log source unavailable');
  const box=$('miner-live-log'),previous=box.scrollTop;
  if(box.textContent!==data.text)box.textContent=data.text||'No entries from this log source yet.';
  box.scrollTop=$('log-follow').checked?box.scrollHeight:previous;
  text('log-freshness','Live · '+time(data.checked_at));
  $('log-freshness').classList.remove('bad');
  text('log-status',`${logLabels[data.state]||data.state} · last checked ${time(data.checked_at)} · updates every 2 seconds`+(source==='worker'&&data.state!=='running'?' · Last saved worker entries; the miner is not currently performing work.':''));
 }catch(error){
  if(sequence!==logRequest||logPaused)return;
  text('log-freshness','Disconnected');$('log-freshness').classList.add('bad');
  text('log-status',error.message+'. Existing entries remain visible as the last observation.');
 }finally{
  if(sequence===logRequest&&!logPaused&&!document.hidden)logTimer=setTimeout(refreshMinerLog,2000);
 }
}
$('log-source').addEventListener('change',()=>{
 ++logRequest;$('miner-live-log').textContent='Loading log source …';refreshMinerLog();
});
$('log-pause').addEventListener('click',()=>{
 logPaused=!logPaused;++logRequest;clearTimeout(logTimer);
 text('log-pause',logPaused?'Fortsetzen':'Pausieren');$('log-pause').setAttribute('aria-pressed',String(logPaused));
 if(logPaused){text('log-freshness','Paused');text('log-status','Display paused. The miner continues running.');}
 else refreshMinerLog();
});
$('log-follow').addEventListener('change',()=>{if($('log-follow').checked)$('miner-live-log').scrollTop=$('miner-live-log').scrollHeight;});
document.addEventListener('visibilitychange',()=>{++logRequest;clearTimeout(logTimer);if(!document.hidden)refreshMinerLog();});
refreshMinerLog();
