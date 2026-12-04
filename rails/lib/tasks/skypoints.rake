# frozen_string_literal: true

require_relative "../skypoints/runner"

namespace :skypoints do
  desc "Create/refresh pipeline schemas, per-country tables and reference data"
  task init: :environment do
    Skypoints::Runner.new.init
    puts "schema ready"
  end

  desc "Load a member file: rake skypoints:load_members[path,source]"
  task :load_members, %i[file source] => :environment do |_t, args|
    res = Skypoints::Runner.new.load_members(args.fetch(:file), args.fetch(:source))
    puts res.slice("load_id", "rows_raw", "rows_valid", "rows_rejected", "rows_applied", "skipped")
  end

  desc "Load a redemption JSON feed: rake skypoints:load_redemptions[path]"
  task :load_redemptions, %i[file] => :environment do |_t, args|
    res = Skypoints::Runner.new.load_redemptions(args.fetch(:file))
    puts res.slice("load_id", "rows_raw", "rows_valid", "rows_rejected", "rows_applied", "skipped")
  end
end
