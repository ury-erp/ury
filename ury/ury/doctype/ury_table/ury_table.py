# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import make_autoname
import re
class URYTable(Document):
    def autoname(self):
        if not self.branch:
            frappe.throw(_("Branch is required to name a URY Table"))
        prefix = re.sub("-+", "-", self.branch.replace(" ", "-"))
        self.name = make_autoname(prefix + "-.##")
