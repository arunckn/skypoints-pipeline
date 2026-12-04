# frozen_string_literal: true

# Read-only view of dq.check_result (one row per data-quality check per load).
class CheckResult < ApplicationRecord
  self.table_name = "dq.check_result"
  self.primary_key = "check_id"
  belongs_to :load_audit, foreign_key: :load_id, primary_key: :load_id, inverse_of: :check_results

  scope :failing, -> { where(status: "FAIL") }

  def readonly? = true
end
