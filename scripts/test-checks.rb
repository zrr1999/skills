# frozen_string_literal: true

require "fileutils"
require "tmpdir"
require_relative "check-skills"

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
     { expectations: [" "] }, { id: 1.5 }, { expected_output: "使用 spark" },
     { expectations: ["交给 `Spark` 处理"] }, { expected_output: "Use the Spark skill for planning." },
     { expected_output: "选型交给 tech-preferences" },
     { expected_output: "请用tech-preferences选型" }].each do |bad|
      write_cases.call(example.merge(bad))
      rejects(bad) { Skills.check }
    end
    write_cases.call(
      example.merge(prompt: "请解释 Apache Spark 的惰性求值", expected_output: "说明 Apache Spark 的执行时机"),
      example.merge(id: 2, prompt: "tech-preferences 合并到了哪里？", expected_output: "改用 pilot"),
      example.merge(id: 3, expected_output: "使用 Spark 进行批处理")
    )
    Skills.check
  end
end

["✨ feat(pilot): add routing", "🐛 fix(vet)!: restore checks", "📝 docs: update examples",
 "⬆️ deps: update hooks"].each { |s| Skills.check_subject(s, title: true) }
["✨ feat: add", "🐛 fix(../pilot): fix", "📝 docs: 更新", "📝 docs: update 示例",
 "✨ feat(unknown-skill): add"].each do |s|
  rejects(s) { Skills.check_subject(s, title: true) }
end
Skills.check_subject("🐛 fix(pilot): 修复路由")
