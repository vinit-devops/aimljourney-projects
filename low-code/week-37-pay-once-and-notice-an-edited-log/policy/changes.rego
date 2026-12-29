# Who may approve a change to money. The database asks for a decision and never decides itself.
package changes

approvers contains person if {
	some person in input.approved_by
	data.rules.roles[person] == "finance"
	person != input.requested_by
}

approvals_needed := 2 if input.amount > data.rules.two_approvals_above

approvals_needed := 1 if input.amount <= data.rules.two_approvals_above

reasons contains "this kind of change is not allowed" if not input.kind in data.rules.kinds

reasons contains sprintf("%d of %d valid approvals", [count(approvers), approvals_needed]) if count(approvers) < approvals_needed

reasons contains "the amount is missing" if not is_number(object.get(input, "amount", null))

decision := {"allowed": count(reasons) == 0, "reasons": concat("; ", sort(reasons))}
