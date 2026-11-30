// Calls to the FEC Import document's whitelisted methods, with the desk session.

export async function call_method(name, method, args = {}) {
	const url = `/api/v2/document/FEC%20Import/${encodeURIComponent(name)}/method/${method}`;
	const response = await fetch(url, {
		method: "POST",
		headers: {
			Accept: "application/json",
			"Content-Type": "application/json",
			"X-Frappe-CSRF-Token": window.frappe?.csrf_token,
		},
		body: JSON.stringify(args),
	});
	const payload = await response.json().catch(() => ({}));
	if (!response.ok) throw new Error(server_message(payload) || response.statusText);
	return payload.data;
}

// Upload privately and attach to the import, which reads its file through the attachment.
export async function upload_file(file, docname) {
	const body = new FormData();
	body.append("file", file, file.name);
	body.append("is_private", "1");
	body.append("doctype", "FEC Import");
	body.append("docname", docname);
	body.append("fieldname", "fec_file");
	const response = await fetch("/api/method/upload_file", {
		method: "POST",
		headers: { Accept: "application/json", "X-Frappe-CSRF-Token": window.frappe?.csrf_token },
		body,
	});
	const payload = await response.json().catch(() => ({}));
	if (!response.ok || !payload.message?.file_url) throw new Error();
	return payload.message.file_url;
}

function server_message(payload) {
	const errors = payload?.errors || [];
	return errors
		.map((error) => error.message)
		.filter(Boolean)
		.join("\n");
}
