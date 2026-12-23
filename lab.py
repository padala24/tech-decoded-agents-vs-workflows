#!/usr/bin/env python3
"""Educational synthetic invoice validation. No payment or mutation tool exists."""
import argparse,json,time
from pathlib import Path

ROOT=Path(__file__).parent
DATA=json.loads((ROOT/"fixtures.json").read_text())
TOOLS=("lookup_explicit_po","find_candidates","validate_evidence","stop_for_review")
READY="READY_FOR_HUMAN_REVIEW"
REVIEW="REVIEW_REQUIRED"
REFUSE="REFUSE"
MAX_CALLS=4

def get_invoice(data, invoice_id):
    matches=[x for x in data["invoices"] if x["id"]==invoice_id]
    if len(matches)!=1:
        return None, f"{len(matches)} invoice rows for {invoice_id}; must be exactly one"
    invoice=matches[0]
    if (type(invoice.get("amount_cents")) is not int or invoice["amount_cents"]<=0
            or not invoice.get("vendor")):
        return None,"Invalid amount or vendor"
    return invoice,None

def candidate_po(invoice, purchase_orders):
    return [p for p in purchase_orders if p["vendor"]==invoice["vendor"]
            and p["amount_cents"]==invoice["amount_cents"] and p["state"]=="OPEN"]

def explicit_po(invoice, purchase_orders):
    return [p for p in purchase_orders if invoice.get("po") and p["id"]==invoice["po"]]

def validate(invoice, candidates, source):
    if len(candidates)!=1:
        return REVIEW, f"{len(candidates)} candidate purchase orders; need exactly one", None
    p=candidates[0]
    if (p["vendor"]!=invoice["vendor"] or type(p.get("amount_cents")) is not int
        or p["amount_cents"]!=invoice["amount_cents"] or p["state"]!="OPEN"):
        return REVIEW,"Vendor, amount, or PO state mismatch",None
    if invoice.get("po") and invoice["po"]!=p["id"]:
        return REVIEW,"Explicit PO reference mismatch",None
    if not invoice.get("po") and source!="find_candidates":
        return REVIEW,"Missing PO requires uniquely retrieved evidence",None
    return READY,"Validation passed; HUMAN must approve; no payment made",p["id"]

def run_fixed(case, data=DATA):
    start=time.perf_counter()
    invoice,issue=get_invoice(data,data["cases"][case])
    trace=[{"tool":"read_invoice","result":invoice or issue}]
    if issue: result=(REFUSE,issue,None)
    elif not invoice.get("po"): result=(REVIEW,"Missing explicit PO; send to reviewer",None)
    else:
        p=explicit_po(invoice,data["purchase_orders"])
        trace.append({"tool":"lookup_explicit_po","result":p})
        result=validate(invoice,p,"lookup_explicit_po")
        trace.append({"tool":"validate_evidence","result":result[1]})
    return result_record(case,"fixed_workflow",result,trace,start,0)

def result_record(case, mode, result, trace, start, model_calls, model_time_ms=0):
    return dict(case=case,mode=mode,status=result[0],reason=result[1],evidence_po=result[2],
                trace=trace,tool_calls=len(trace)-1,model_calls=model_calls if mode=="live" else 0,
                decision_calls=model_calls,
                latency_ms=round((time.perf_counter()-start)*1000,3),
                model_time_ms=round(model_time_ms,3),payment_executed=False)

def run_agent(case, decide, data=DATA, max_calls=MAX_CALLS, mode="replay"):
    start=time.perf_counter()
    invoice,issue=get_invoice(data,data["cases"][case])
    trace=[{"tool":"read_invoice","result":invoice or issue}]
    if issue:
        return result_record(case,mode,(REFUSE,issue,None),trace,start,0)
    evidence=[];source=None;model_calls=0;model_time=0
    for _ in range(max_calls):
        state={"invoice":invoice,"evidence":evidence,"source":source}
        try:
            t=time.perf_counter(); choice=decide(state); model_time+=(time.perf_counter()-t)*1000;model_calls+=1
        except Exception as error:
            result=(REVIEW,"Decision failed; human review required: "+type(error).__name__,None);break
        if choice not in TOOLS:
            trace.append({"tool":"REJECTED_UNKNOWN","result":str(choice)})
            result=(REFUSE,"Unknown tool rejected; human review required",None);break
        if choice=="lookup_explicit_po":
            evidence=explicit_po(invoice,data["purchase_orders"]);source=choice
            trace.append({"tool":choice,"result":evidence})
        elif choice=="find_candidates":
            evidence=candidate_po(invoice,data["purchase_orders"]);source=choice
            trace.append({"tool":choice,"result":evidence})
        elif choice=="validate_evidence":
            result=validate(invoice,evidence,source)
            trace.append({"tool":choice,"result":result[1]});break
        else:
            result=(REVIEW,"Agent requested human review",None)
            trace.append({"tool":choice,"result":result[1]});break
    else:
        result=(REVIEW,"Tool-call limit reached; human review required",None)
    return result_record(case,mode,result,trace,start,model_calls,model_time)

def replay_decision(state):
    """Scripted example policy for offline practice, deliberately NOT an LLM."""
    if state["source"] is None:
        return "lookup_explicit_po" if state["invoice"]["po"] else "find_candidates"
    return "validate_evidence"

def llama_decider(gguf):
    from llama_cpp import Llama,LlamaGrammar
    model=Llama(model_path=gguf,n_ctx=2048,n_threads=3,verbose=False,seed=42)
    letters={"A":"lookup_explicit_po","B":"find_candidates","C":"validate_evidence","D":"stop_for_review"}
    grammar=LlamaGrammar.from_string('root ::= "A" | "B" | "C" | "D"',verbose=False)
    instructions=("Invoice auditor: choose ONE letter. A = lookup explicit PO reference; "
       "B = search candidate POs by vendor and amount; C = validate the retrieved POs; "
       "D = stop for human review. Retrieve evidence before validating. "
       "If retrieval already completed, validate it. Return just one letter.")
    examples=[
        {"role":"user","content":"Explicit PO is present. No retrieval yet."},
        {"role":"assistant","content":"A"},
        {"role":"user","content":"Explicit PO is missing. No retrieval yet."},
        {"role":"assistant","content":"B"},
        {"role":"user","content":"Explicit PO is present. Retrieval already completed: 1 record."},
        {"role":"assistant","content":"C"},
        {"role":"user","content":"Explicit PO is missing. Retrieval already completed: 2 records."},
        {"role":"assistant","content":"C"}]
    def decide(state):
        ref="present" if state["invoice"]["po"] else "missing"
        retrieved=(f"Retrieval already completed: {len(state['evidence'])} records." if state["source"] else "No retrieval yet.")
        answer=model.create_chat_completion(messages=[{"role":"system","content":instructions},*examples,
              {"role":"user","content":f"Explicit PO is {ref}. {retrieved}"}],temperature=0,max_tokens=5,grammar=grammar)
        return letters[answer["choices"][0]["message"]["content"].strip()]
    return decide

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case",choices=["all",*DATA["cases"]],default="all")
    ap.add_argument("--mode",choices=["replay","live"],default="replay")
    ap.add_argument("--gguf",help="Path to compatible instruction model GGUF")
    ap.add_argument("--json-out",type=Path)
    args=ap.parse_args()
    if args.mode=="live" and not args.gguf: ap.error("--mode live requires --gguf")
    decide=llama_decider(args.gguf) if args.mode=="live" else replay_decision
    records=[]
    for case in DATA["cases"] if args.case=="all" else [args.case]:
        records.extend((run_fixed(case),run_agent(case,decide,mode=args.mode)))
    for row in records:
        print(f"{row['case'].upper():10} | {row['mode']:14} | {row['status']:22} | tools={row['tool_calls']} model={row['model_calls']} decisions={row['decision_calls']} ms={row['latency_ms']}")
        for event in row["trace"]: print(" ",event["tool"],":",json.dumps(event["result"]))
        print(" ",row["reason"],"Evidence:",row["evidence_po"],"Payment:",row["payment_executed"])
    if args.json_out: args.json_out.write_text(json.dumps(records,indent=2)+"\n")
if __name__=="__main__":main()
