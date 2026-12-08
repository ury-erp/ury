frappe.ui.form.on("Quality Review", {
    refresh: function (frm) {
        let user = frappe.session.user;
        frm.set_value('employee', user);
        if (!frm.doc.branch) {
            try {
                frappe.call({
                    method: "ury.ury_pos.api.getBranch",
                    args: {
                        user: frappe.session.user,
                    },
                    callback: function (response) {
                        if (!response.message) {
                            frappe.msgprint("User is not Associated with any Branch.");
                            return;
                        }
                        var branch_name = response.message;
                        frm.set_value("branch", branch_name)
                    }
                });
            }
            catch (err) {
                console.error("An error occurred:", err);
            }

        }
        // role_profile_name is a permlevel-1 field on User; read it through a
        // whitelisted method that returns only the session user's own data.
        frappe.xcall("ury.ury.api.session_user.get_session_user_access")
            .then(access => {
                if (access.role_profile_name) {
                    frm.set_query("goal", {
                        filters: {
                            "custom_role": access.role_profile_name
                        }
                    });
                }
            });
    }
})
