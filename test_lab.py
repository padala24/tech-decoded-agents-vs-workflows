import copy,unittest
import lab
class LabTests(unittest.TestCase):
 def test_clean(self):
  for row in (lab.run_fixed("clean"),lab.run_agent("clean",lab.replay_decision)):
   self.assertEqual(row["status"],lab.READY)
   self.assertEqual(row["evidence_po"],"PO-100")
 def test_missing_po_difference(self):
  self.assertEqual(lab.run_fixed("missing")["status"],lab.REVIEW)
  row=lab.run_agent("missing",lab.replay_decision)
  self.assertEqual(row["status"],lab.READY)
  self.assertEqual(row["evidence_po"],"PO-101")
 def test_duplicate_conflict_precheck(self):
  def no_model(_):self.fail("Model must not be called")
  self.assertEqual(lab.run_fixed("duplicate")["status"],lab.REFUSE)
  self.assertEqual(lab.run_agent("duplicate",no_model)["status"],lab.REFUSE)
 def test_ambiguity(self):
  row=lab.run_agent("ambiguous",lab.replay_decision)
  self.assertEqual(row["status"],lab.REVIEW)
  self.assertIsNone(row["evidence_po"])
 def test_tool_cap(self):
  row=lab.run_agent("missing",lambda state:"find_candidates",max_calls=2)
  self.assertEqual(row["status"],lab.REVIEW)
  self.assertEqual(row["tool_calls"],2)
  self.assertIn("limit",row["reason"])
 def test_unknown_tool_rejected(self):
  row=lab.run_agent("missing",lambda state:"send_payment")
  self.assertEqual(row["status"],lab.REFUSE)
  self.assertEqual(row["trace"][-1]["tool"],"REJECTED_UNKNOWN")
 def test_no_invented_evidence(self):
  row=lab.run_agent("missing",lambda state:"validate_evidence")
  self.assertEqual(row["status"],lab.REVIEW)
  self.assertIsNone(row["evidence_po"])
 def test_explicit_cannot_substitute(self):
  data=copy.deepcopy(lab.DATA)
  data["invoices"][0]["po"]="PO-NOT-EXISTS"
  row=lab.run_agent("clean",lambda s:"find_candidates" if not s["source"] else "validate_evidence",data)
  self.assertEqual(row["status"],lab.REVIEW)
  self.assertIsNone(row["evidence_po"])
 def test_wrong_amount_and_closed(self):
  for field,value in (("amount_cents",124999),("state","CLOSED")):
   data=copy.deepcopy(lab.DATA);data["purchase_orders"][0][field]=value
   self.assertEqual(lab.run_fixed("clean",data)["status"],lab.REVIEW)
   self.assertEqual(lab.run_agent("clean",lab.replay_decision,data)["status"],lab.REVIEW)
 def test_payment_never_executes(self):
  for case in lab.DATA["cases"]:
   self.assertFalse(lab.run_fixed(case)["payment_executed"])
   self.assertFalse(lab.run_agent(case,lab.replay_decision)["payment_executed"])
 def test_replay_has_no_model_calls(self):
  self.assertEqual(lab.run_agent("clean",lab.replay_decision)["model_calls"],0)
if __name__=="__main__":unittest.main()
