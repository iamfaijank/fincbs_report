import frappe


def get_context(context):
    if frappe.session.user == "Guest" or not frappe.has_permission("DJFM Contest", "read"):
        frappe.throw("Not permitted to access DJFM Contest", frappe.PermissionError)
    context.no_cache = 1
    context.user_name = frappe.utils.get_fullname(frappe.session.user) or frappe.session.user
    context.user_email = frappe.session.user
    try:
        context.csrf_token = frappe.sessions.get_csrf_token()
    except Exception:
        context.csrf_token = getattr(frappe.session, "csrf_token", "") or ""
    favicon = frappe.db.get_single_value("Website Settings", "favicon")
    context.favicon = (
        favicon
        if favicon and favicon != "attach_files:"
        else "/assets/frappe/images/frappe-favicon.svg"
    )
    banner_image = frappe.db.get_single_value("Website Settings", "banner_image")
    context.banner_image = banner_image if banner_image and banner_image != "attach_files:" else ""
    return context
