'use strict';
function unsigned(value){
 if(typeof value==='number'&&!Number.isSafeInteger(value))throw Error('Unsafe voucher integer');
 const s=String(value);if(!/^(?:0|[1-9][0-9]*|0x[0-9a-fA-F]+)$/.test(s))throw Error('Invalid voucher amount');
 const n=BigInt(s);if(n<0n||n>=(1n<<128n))throw Error('Voucher amount outside u128');return n.toString();
}
function issuedForAccount(section,method,values,account,instruments){
 if(section!=='ledger'||method!=='Issued')return null;
 if(!Array.isArray(values)||values.length!==3)throw Error('Voucher event schema changed');
 if(values[1]!==account||!instruments.has(values[0]))return null;
 return {instrument:values[0],units_raw:unsigned(values[2])};
}
module.exports={unsigned,issuedForAccount};
