// Exact decimal formatting: no Number conversion of u128 voucher balances.
function voucherUnits(raw){
 if(typeof raw!=='string'||!/^(0|[1-9][0-9]*)$/.test(raw))return '—';
 const n=BigInt(raw),scale=10n**18n,whole=(n/scale).toString().replace(/\B(?=(\d{3})+(?!\d))/g,','),fraction=(n%scale).toString().padStart(18,'0').replace(/0+$/,'');
 return whole+(fraction?'.'+fraction:'');
}
function paintVouchers(){
 const v=state?.vouchers,fresh=v?.checked_at&&Date.now()-Date.parse(v.checked_at)<120000&&!v.stale&&!state.poll_error,complete=fresh&&v.complete;
 text('voucher-status',!v?.checked_at?'Starting reconciliation':!fresh?'Last confirmed snapshot':complete?'Confirmed at finality':'Synchronizing');
 const show=!!v?.checked_at&&v.complete; // a stale confirmed total stays labelled as historical
 text('voucher-total',show?feeAmount(v.total_earned_raw):'—');
 $('voucher-total').title=show?voucherUnits(v.total_earned_raw):'';
 text('voucher-held',v?.checked_at?feeAmount(v.total_held_raw):'—');
 $('voucher-held').title=v?.checked_at?voucherUnits(v.total_held_raw):'';
 const ids={Agent:'voucher-agent',MinerBlockReward:'voucher-block',MinerInferenceFee:'voucher-inference'};
 for(const [source,id]of Object.entries(ids)){const row=v?.instruments?.find(x=>x.source===source);text(id,show&&row?feeAmount(row.earned_raw):'—');$(id).title=show&&row?voucherUnits(row.earned_raw):'';}
 text('voucher-progress',v?.checked_at?`Campaign start # ${fmt(v.cutoff)} · verified through # ${fmt(v.through_block)} / ${fmt(v.head)}${v.remaining_blocks?' · '+fmt(v.remaining_blocks)+' blocks remaining':''} · ${time(v.checked_at)}`:'Finalized issuance is read independently of the local miner at the private RPC.');
 text('voucher-error',v?.error||(!fresh&&v?.checked_at?'Stale observation; current earnings unconfirmed.':''));
 if(fresh&&typeof v.active==='boolean'){text('voucher-phase',v.active?'Vouchers active':'Campaign ended');text('voucher-phase-detail',`From block ${fmt(v.cutoff)} · separate mainnet terms`);}
 if(typeof paintDashboardVouchers==='function')paintDashboardVouchers();
}
setInterval(()=>{if(typeof state!=='undefined'&&state)paintVouchers();},1000);
