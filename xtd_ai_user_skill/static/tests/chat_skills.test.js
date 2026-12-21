import {describe, expect, test} from "@odoo/hoot";

import {filterSkills, parseSkillText} from "@xtd_ai_user_skill/js/chat_skills.esm";

const SKILLS = [
    {command: "lee-facturas", name: "Leer facturas"},
    {command: "lista-clientes", name: "Lista"},
];

describe.current.tags("headless");

test("a known /command is parsed with its free text", () => {
    expect(parseSkillText("/lee-facturas  las de enero ", SKILLS)).toEqual({
        command: "lee-facturas",
        text: "las de enero",
    });
    expect(parseSkillText("/lee-facturas", SKILLS)).toEqual({
        command: "lee-facturas",
        text: "",
    });
});

test("an unknown or malformed command is a plain message", () => {
    expect(parseSkillText("/otra cosa", SKILLS)).toBe(null);
    expect(parseSkillText("hola /lee-facturas", SKILLS)).toBe(null);
    expect(parseSkillText("/LEE-facturas", SKILLS)).toBe(null);
    expect(parseSkillText("", SKILLS)).toBe(null);
});

test("autocomplete only while the command is being typed", () => {
    expect(filterSkills("/", SKILLS).length).toBe(2);
    expect(filterSkills("/lee", SKILLS).map((s) => s.command)).toEqual(["lee-facturas"]);
    expect(filterSkills("/lee-facturas texto", SKILLS)).toEqual([]);
    expect(filterSkills("hola", SKILLS)).toEqual([]);
});
