const assert=require('node:assert/strict');
const {unsigned,issuedForAccount,voucherEventRegistry,minerPayout}=require('./voucher-evidence.cjs');
const ids=new Set(['instrument']);
assert.equal(unsigned('0xffffffffffffffffffffffffffffffff'),((1n<<128n)-1n).toString());
assert.throws(()=>unsigned(9007199254740992));assert.throws(()=>unsigned('-1'));assert.throws(()=>unsigned((1n<<128n).toString()));
assert.equal(issuedForAccount('ledger','Transferred',['instrument','from','wallet','99'],'wallet',ids),null);
assert.equal(issuedForAccount('assets','Issued',['instrument','wallet','99'],'wallet',ids),null);
assert.equal(issuedForAccount('ledger','Issued',['instrument','other','99'],'wallet',ids),null);
assert.equal(issuedForAccount('ledger','Issued',['unknown','wallet','99'],'wallet',ids),null);
assert.deepEqual(issuedForAccount('ledger','Issued',['instrument','wallet','0x20000000000001'],'wallet',ids),{instrument:'instrument',units_raw:'9007199254740993'});
assert.throws(()=>issuedForAccount('ledger','Issued',[],'wallet',ids));
const fields=[['instrument','H256'],['beneficiary','AccountId32'],['units','u128']]
 .map(([name,type])=>({name:{unwrapOrDefault:()=>name},type}));
const registry={lookup:{getTypeDef:type=>({type})}};
const view={events:{ledger:{Issued:{meta:{fields}}}},registry};
assert.equal(voucherEventRegistry(view),registry);
fields[2].type='u64';
assert.throws(()=>voucherEventRegistry(view),/Voucher event schema changed/);
assert.throws(()=>voucherEventRegistry({events:{},registry}),/Voucher event schema changed/);
const reward={section:'blockRewards',method:'MinerRewarded',
 meta:{fields:[{name:{unwrapOrDefault:()=>'miner'},type:'AccountId32'},{name:{unwrapOrDefault:()=>'amount'},type:'u128'}]},
 data:[{eq:address=>address==='wallet'},9007199254740993n]};
assert.deepEqual(minerPayout(reward,'wallet',registry),{paid_raw:'9007199254740993'});
assert.equal(minerPayout(reward,'other',registry),null);
assert.equal(minerPayout({...reward,method:'MinerRewardFailed'},'wallet',registry),null);
const settled={section:'computeChannel',method:'Settled',
 meta:{fields:[{name:{unwrapOrDefault:()=>'channel_id'},type:'H256'},{name:{unwrapOrDefault:()=>'miner_paid'},type:'u128'}]},
 data:[{toHex:()=>'0x'+'a'.repeat(64)},9n]};
assert.deepEqual(minerPayout(settled,'wallet',registry),{channel:'0x'+'a'.repeat(64),paid_raw:'9'});
assert.equal(minerPayout({...settled,method:'TimedOutRefunded'},'wallet',registry),null);
console.log('Voucher evidence checks passed');
