# frozen_string_literal: true

require "skypoints/runner"

# Enqueue when a file lands, e.g. IngestFeedJob.perform_later("members", "/data/in/members_20240115.txt", "skypoints_pipe").
# Safe to retry: the pipeline derives load_id from the file content and skips a file it already loaded.
class IngestFeedJob < ApplicationJob
  queue_as :default
  retry_on Skypoints::CommandFailed, wait: :polynomially_longer, attempts: 5

  def perform(kind, path, source = nil)
    runner = Skypoints::Runner.new
    case kind
    when "members" then runner.load_members(path, source || raise(ArgumentError, "source required"))
    when "redemptions" then runner.load_redemptions(path)
    else raise ArgumentError, "unknown feed kind: #{kind}"
    end
  end
end
