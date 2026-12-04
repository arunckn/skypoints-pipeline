# frozen_string_literal: true

# Read-only view of dq.load_audit (one row per file load).
class LoadAudit < ApplicationRecord
  self.table_name = "dq.load_audit"
  self.primary_key = "load_id"
  has_many :check_results, foreign_key: :load_id, primary_key: :load_id, inverse_of: :load_audit

  def readonly? = true
end
