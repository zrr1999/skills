# frozen_string_literal: true

module Message
  PREFIX = /\A(?:(?:✨ feat|🐛 fix)\((?<skill>[a-z0-9]+(?:-[a-z0-9]+)*)\)|(?:📝 docs|🔧 chore)(?:\([a-z0-9-]+\))?): (?<subject>.+)\z/

  def self.check(subject, title: false)
    match = PREFIX.match(subject)
    unless match && !match[:subject].strip.empty?
      raise "Expected ✨ feat(skill), 🐛 fix(skill), 📝 docs or 🔧 chore followed by ': subject'"
    end
    if match[:skill] && !File.file?(File.expand_path("../skills/#{match[:skill]}/SKILL.md", __dir__))
      raise "Unknown skill scope: #{match[:skill]}"
    end
    text = match[:subject]
    if title && (!text.match?(/\A[A-Za-z]/) || text.match?(/[\p{Han}\p{Kana}\p{Hiragana}\p{Hangul}]/))
      raise "Use an English PR title starting with a verb"
    end
  end
end

if $PROGRAM_NAME == __FILE__
  begin
    if ARGV.empty?
      Message.check(ENV.fetch("PR_TITLE"), title: true)
    else
      Message.check(File.open(ARGV.fetch(0), &:readline).chomp)
    end
  rescue RuntimeError, EOFError, KeyError => e
    abort e.message
  end
end
