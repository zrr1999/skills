# frozen_string_literal: true

require "fileutils"
require "tmpdir"
require_relative "check-skills"
require_relative "check-message"

def rejects(label)
  yield
rescue RuntimeError, JSON::ParserError, Psych::Exception
  return
else
  abort "Accepted invalid fixture: #{label}"
end

Dir.mktmpdir do |root|
  Dir.chdir(root) do
    entry = "skills/demo/SKILL.md"
    suite = "evals/demo/evals.json"
    FileUtils.mkdir_p(%w[skills/demo/references evals/demo])
    File.write("skills/demo/references/ok.md", "OK\n")
    doc = "---\nname: demo\ndescription: >\n  Demo task\n---\n[ref](references/ok.md)\n"
    example = { id: 1, prompt: "task", expected_output: "done", files: [], expectations: ["works"] }
    write_cases = lambda { |*cases| File.write(suite, { skill_name: "demo", evals: cases }.to_json) }
    write_cases.call(example)
    File.write(entry, doc)
    Skills.check

    ["name: other", "name: demo\nname: demo", "name: demo\nrole: reviewer", "name: demo\nmetadata: invalid",
     "name: demo\nbad: [", "name: demo\ndescription: ''"].each do |field|
      File.write(entry, doc.sub("name: demo", field))
      rejects(field) { Skills.check }
    end
    [doc.sub("Demo task", " "), doc.sub("Demo task", "x" * 1025), doc.lines.first(5).join,
     doc.sub("ok.md", "gone.md"),
     doc + "`references/absent.md`", doc + "[eval](../../evals/demo/evals.json)"].each do |bad|
      File.write(entry, bad)
      rejects(bad) { Skills.check }
    end
    File.write(entry, doc)
    %w[skills/demo/references/evals.json skills/demo/references/SKILL.md
       skills/demo/references/evals skills/empty evals/unowned].each do |path|
      FileUtils.mkdir_p(path)
      rejects(path) { Skills.check }
      Dir.rmdir(path)
    end
    File.symlink("../../evals/demo", "skills/demo/answers")
    rejects("symlink to answers") { Skills.check }
    File.unlink("skills/demo/answers")
    File.unlink(suite)
    rejects("missing suite") { Skills.check }
    write_cases.call(example, example)
    rejects("duplicate ID") { Skills.check }
    [{ prompt: "\n " }, { expected_output: "" }, { files: [nil] }, { expectations: [] },
     { expectations: [" "] }, { id: 1.5 }, { prompt: "使用 spark" }].each do |bad|
      write_cases.call(example.merge(bad))
      rejects(bad) { Skills.check }
    end
    write_cases.call(example)
    Skills.check
  end
end

["✨ feat(pilot): add routing", "🐛 fix(vet): restore checks", "📝 docs: update examples",
 "🔧 chore(ci): update hooks"].each { |s| Message.check(s, title: true) }
["feat(pilot): add", "✨ feat: add", "🐛 feat(vet): fix", "📝 docs:  ", "📝 docs: 更新",
 "📝 docs: add\nunexpected", "📝 docs: update 示例", "✨ feat(unknown-skill): add"].each do |s|
  rejects(s) { Message.check(s, title: true) }
end
Message.check("🐛 fix(pilot): 修复路由")
