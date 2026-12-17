import unittest
from backend.document_policy import approval_document_diagnosis


def doc(kind, status):
    return {"document_type": kind, "review_status": status}


class ApprovalDocumentDiagnosisTest(unittest.TestCase):
    def test_initial_requires_license_and_one_supporting_alias(self):
        for alias in ["财务报表", "最近一期财务报表", "主要业务合同", "征信授权书"]:
            self.assertTrue(approval_document_diagnosis("document_upload", {}, [doc("营业执照", "verified"), doc(alias, "verified")])["ready"])
        missing=approval_document_diagnosis("document_upload", {}, [doc("最近一期财务报表", "verified")])
        self.assertEqual(missing["missing"], ["营业执照"])
        self.assertFalse(missing["ready"])

    def test_pending_and_rejected_are_not_verified(self):
        result=approval_document_diagnosis("document_upload", {}, [doc("营业执照", "pending_review"),doc("财务报表", "rejected")])
        self.assertEqual(result["pending"], ["营业执照"])
        self.assertEqual(len(result["exceptions"]), 1)
        self.assertEqual(len(result["required_missing"]), 2)

    def test_supplement_has_extra_requirements_and_financial_equivalents(self):
        rows=[doc(kind,"verified") for kind in ["营业执照","近三年审计报告","征信授权书"]]
        data={"_workflow":{"required_supplement_types":["行业资质证书"]}}
        self.assertEqual(approval_document_diagnosis("supplement", data, rows)["missing"], ["行业资质证书"])
        rows.append(doc("行业资质证书","verified"))
        self.assertTrue(approval_document_diagnosis("supplement",data,rows)["ready"])

    def test_preserves_current_server_policy_over_all_associated_records(self):
        rows=[doc("营业执照","verified"),doc("财务报表","verified"),doc("财务报表","needs_supplement")]
        self.assertTrue(approval_document_diagnosis("document_upload",{},rows)["ready"])
        blocked=approval_document_diagnosis("document_upload",{"_workflow":{"active_document_correction_ids":["TASK"]}},rows)
        self.assertFalse(blocked["ready"])
        self.assertIn("未完成的补件任务",blocked["exceptions"])
        with self.assertRaises(ValueError):
            approval_document_diagnosis("scoring",{},rows)
