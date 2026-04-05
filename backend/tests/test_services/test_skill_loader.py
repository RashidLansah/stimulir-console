from app.services.skill_loader import SkillDefinition, get_skill_context_block


def test_get_skill_context_block_degrades_inline_widget_for_slack():
    skill = SkillDefinition(
        schema={
            "id": "finance_close_tracker",
            "name": "Finance Close Tracker",
            "domain": "finance_ops",
            "output_format": "inline_widget",
            "inline": True,
        },
        skill_md=(
            "# Finance Close Tracker\n\n"
            "## Output format\n"
            "Generate raw HTML widgets between prose paragraphs.\n"
        ),
    )

    block = get_skill_context_block(skill, response_surface="slack")

    assert 'format="slack_text"' in block
    assert "Do NOT output HTML" in block
    assert "<div" not in block
    assert "sendPrompt(" not in block
