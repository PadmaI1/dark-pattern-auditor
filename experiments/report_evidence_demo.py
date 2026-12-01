from reports.report import create_audit_evidence


text_element = {
    "element_type": "urgency_claim",
    "evidence": "Only 2 items left!",
    "explanation": "Displays limited availability."
}


image_element = {
    "element_type": "paid_addon",
    "evidence": "Insurance",
    "explanation": "An additional paid service.",
    "evidence_type": "textual",
    "source_screen": 2
}


print("TEXT EVIDENCE:")

text_evidence = create_audit_evidence(text_element)

print(text_evidence.model_dump_json(indent=2))


print("\nIMAGE EVIDENCE:")

image_evidence = create_audit_evidence(image_element)

print(image_evidence.model_dump_json(indent=2))