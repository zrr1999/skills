# frozen_string_literal: true

require "find"
require "json"
require "yaml"

module Skills
  NAME = /\A[a-z0-9]+(?:-[a-z0-9]+)*\z/
  FIELDS = %w[name description license compatibility metadata allowed-tools].freeze
  RETIRED_ROUTE = /
    (?<![\w-])(?:git-worktrees|quality-audit|modern-python|tech-preferences|unix-software-design|
                agent-cli-toolkit|new-project|maintain-project|learn-project|spark-code-review|
                github:yeet|github:gh-fix-ci)(?![\w-]) |
    (?:交给|路由到|调用|加载|由)\s*[`$]?[Ss]park(?![\w-]) |
    使用\s*spark(?![\w-]) | (?<![\w-])[Ss]park\s+skill\b
  /x

  def self.text?(value)
    value.is_a?(String) && value.match?(/[^[:space:]]/)
  end

  # ZenDev handles syntax and emoji.
  def self.check_subject(subject, title: false)
    header, _, text = subject.partition(" ").last.partition(": ")
    if header.match?(/\A(?:feat|fix)\b/)
      name = header[/\(([^()]+)\)!?\z/, 1]
      unless name && NAME.match?(name) && File.file?("skills/#{name}/SKILL.md")
        raise "Use an existing skill name as the feat/fix scope"
      end
    end
    if title && (!text.match?(/\A[A-Za-z]/) || text.match?(/[\p{Han}\p{Kana}\p{Hiragana}\p{Hangul}]/))
      raise "Use an English PR title starting with a verb"
    end
  end

  def self.check_eval(path, name)
    data = JSON.parse(File.read(path))
    unless data.is_a?(Hash) && data["skill_name"] == name &&
           data["evals"].is_a?(Array) && !data["evals"].empty?
      raise "#{path}: missing or mismatched eval suite"
    end
    ids = {}
    data["evals"].each_with_index do |item, index|
      unless item.is_a?(Hash) && item["id"].is_a?(Integer) &&
             text?(item["prompt"]) && text?(item["expected_output"]) &&
             item["files"].is_a?(Array) && item["files"].all? { |s| text?(s) } &&
             item["expectations"].is_a?(Array) && !item["expectations"].empty? &&
             item["expectations"].all? { |s| text?(s) }
        raise "#{path}: invalid case at index #{index}"
      end
      id = item.fetch("id")
      raise "#{path}: duplicate case #{id}" if ids[id]
      answers = [item["expected_output"], *item["expectations"]]
      raise "#{path}: retired route in case #{id}" if answers.any?(RETIRED_ROUTE)
      ids[id] = true
    end
  end

  def self.check_frontmatter(file, name)
    header, body = File.read(file).match(/\A---\r?\n(.*?)\r?\n---\r?\n(.*)\z/m)&.captures
    raise "#{file}: missing frontmatter or body" unless header && text?(body)
    meta = YAML.safe_load(header)
    unless meta.is_a?(Hash) && meta["name"] == name && text?(meta["description"]) &&
           meta["description"].size <= 1024 && (!meta.key?("metadata") || meta["metadata"].is_a?(Hash)) &&
           (meta.keys - FIELDS).empty? && YAML.parse(header).root.children.size == meta.size * 2
      raise "#{file}: invalid name, description, metadata or duplicate/unknown fields"
    end
  end

  def self.check_links(file, dir)
    body = File.read(file)
    links = body.scan(/\]\(([^)\s]+)(?:\s+"[^"]*")?\)/).flatten
    links.concat(body.scan(/`((?:references|scripts|assets)\/[\w.\/-]+)`/).flatten)
    links.each do |link|
      next if link.match?(%r{\A(?:[a-z]+:|#)}i)
      target = File.expand_path(link.split(/[?#]/, 2).first, File.dirname(file))
      unless target.start_with?(File.expand_path(dir) + "/") && File.exist?(target)
        raise "#{file}: invalid package reference #{link}"
      end
    end
  end

  def self.check
    names = Dir.children("skills").sort - [".DS_Store"]
    raise "no skills" if names.empty?
    orphans = Dir.children("evals") - names - [".DS_Store"]
    raise "orphan evals: #{orphans.join(', ')}" unless orphans.empty?
    names.each do |name|
      dir = "skills/#{name}"
      entry = "#{dir}/SKILL.md"
      suite = "evals/#{name}/evals.json"
      raise "#{dir}: invalid skill name" unless NAME.match?(name) && name.size <= 64
      raise "#{entry}: missing entry point" unless File.file?(entry)
      raise "#{suite}: linked evals" if File.symlink?("evals/#{name}") || File.symlink?(suite)
      raise "#{suite}: missing suite" unless File.file?(suite)
      Find.find(dir, ignore_error: false) do |path|
        base = File.basename(path)
        raise "#{path}: symlink in package" if File.symlink?(path)
        raise "#{path}: bundled evals" if %w[evals evals.json].include?(base.downcase)
        raise "#{path}: nested entry point" if base == "SKILL.md" && path != entry
        check_links(path, dir) if File.file?(path) && path.end_with?(".md")
      end
      check_frontmatter(entry, name)
      check_eval(suite, name)
    end
  end
end

if $PROGRAM_NAME == __FILE__
  begin
    Dir.chdir(File.expand_path("..", __dir__)) do
      if ARGV.first == "--commit-msg"
        Skills.check_subject(File.open(ARGV.fetch(1), &:readline).chomp)
      else
        Skills.check
        title = ENV.fetch("SKILLS_PR_TITLE", "")
        Skills.check_subject(title, title: true) unless title.empty?
      end
    end
  rescue RuntimeError, SystemCallError, EOFError, IndexError, Psych::Exception, JSON::ParserError => e
    abort e.message
  end
end
