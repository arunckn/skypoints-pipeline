# frozen_string_literal: true

# GET /loads        recent loads with row counts
# GET /loads/:id    one load plus its failing / informational data-quality checks
class LoadsController < ApplicationController
  def index
    render json: LoadAudit.order(started_at: :desc).limit(100)
  end

  def show
    load = LoadAudit.find(params[:id])
    checks = load.check_results.where("status = 'FAIL' OR severity = 'INFO'").order(:check_id)
    render json: { load: load, checks: checks }
  end
end
