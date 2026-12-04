# frozen_string_literal: true

require "json"
require "open3"

module Skypoints
  class CommandFailed < StandardError; end

  # Thin wrapper over the `skypoints` CLI. All business rules stay in the pipeline (sql/ + config/).
  class Runner
    def initialize(bin: ENV.fetch("SKYPOINTS_BIN", "skypoints"), dsn: ENV.fetch("SKYPOINTS_DSN"))
      @bin = bin
      @dsn = dsn
    end

    def init
      run("init")
    end

    def load_members(file, source, feed_date: nil, force: false)
      args = ["load-members", file.to_s, "--source", source.to_s]
      args += ["--feed-date", feed_date.strftime("%Y%m%d")] if feed_date
      args << "--force" if force
      JSON.parse(run(*args, json: true))
    end

    def load_redemptions(file, feed_date: nil, force: false)
      args = ["load-redemptions", file.to_s]
      args += ["--feed-date", feed_date.strftime("%Y%m%d")] if feed_date
      args << "--force" if force
      JSON.parse(run(*args, json: true))
    end

    private

    def run(*args, json: false)
      # --dsn / --json are global options and must come before the sub-command
      cmd = [@bin, "--dsn", @dsn]
      cmd << "--json" if json
      out, err, status = Open3.capture3(*cmd, *args)
      raise CommandFailed, "skypoints #{args.first} failed: #{err.strip}" unless status.success?

      out
    end
  end
end
