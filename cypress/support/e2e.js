// Pull in dodock's support layer wholesale: it registers every desk command
// (cy.login, cy.go_to_list, cy.new_form, cy.fill_field, ...) plus the code-coverage
// support hooks, and swallows uncaught application exceptions. Its own imports resolve
// against apps/frappe/node_modules, so erpnext needs no Cypress dependencies of its own.
import "../../../frappe/cypress/support/e2e";

// erpnext-specific commands, layered on top.
import "./commands";
