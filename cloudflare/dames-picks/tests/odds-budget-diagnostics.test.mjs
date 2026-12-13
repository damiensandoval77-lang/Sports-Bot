import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/worker.js";
import {readOddsBudget} from "../src/odds-query.js";

const failingDb=error=>({prepare(){return {bind(){return this},async first(){throw error}}}});
test("budget failures distinguish D1 limits, schema, binding and service errors without exposing raw details",async()=>{
 const cases=[
  [new Error("D1_ERROR: Your account has exceeded D1's free tier daily row read limit."),"daily_read_limit"],
  [new Error("D1_ERROR: Your account has exceeded D1's free tier daily row write limit."),"daily_write_limit"],
  [new Error("D1_ERROR: Exceeded maximum DB size."),"storage_limit"],
  [new Error("D1_ERROR: no such table: private_table"),"missing_table"],
  [new Error("D1_ERROR: no such column: private_column"),"missing_column"],
  [new Error("D1_COLUMN_NOTFOUND: private_column"),"missing_column"],
  [Object.assign(new Error("private database id"),{code:7404}),"database_not_found"],
  [Object.assign(new Error("private authorization details"),{code:7403}),"database_authorization_failed"],
  [new Error("D1_TYPE_ERROR: private binding value"),"query_type_error"],
  [new Error("D1_ERROR: Network connection lost."),"database_unavailable"],
  [new Error("legacy error",{cause:new Error("D1_ERROR: no such column: private_column")}),"missing_column"],
  [new Error("SELECT private_value; credential=private_secret"),"unknown_database_error"]
 ];
 for(const [error,category] of cases){
  const result=await readOddsBudget(failingDb(error));
  assert.equal(result.status,"market_schema_unavailable");
  assert.equal(result.usage,null,"A failed read must never invent a zero usage balance");
  assert.equal(result.database_error,category);
  assert.doesNotMatch(JSON.stringify(result),/private_|SELECT|credential|D1_ERROR|legacy error/);
 }
 const unbound=await readOddsBudget(null);
 assert.equal(unbound.status,"database_not_connected");
 assert.equal(unbound.usage,null);
});
test("public budget diagnostic remains 503, performs one read and makes no provider request",async()=>{
 let reads=0;
 const db={prepare(){reads++;return {bind(){return this},async first(){throw Error("D1_ERROR: no such table: private_table")}}}};
 const previous=globalThis.fetch;
 globalThis.fetch=()=>{throw Error("Public budget diagnostics must not use upstream fetch")};
 try{
  const response=await worker.fetch(new Request("https://stage.example/api/v1/odds/budget"),{DB:db});
  assert.equal(response.status,503);
  const json=await response.json();
  assert.equal(json.database_error,"missing_table");
  assert.equal(json.usage,null);
  assert.equal(reads,1);
 }finally{globalThis.fetch=previous}
});
