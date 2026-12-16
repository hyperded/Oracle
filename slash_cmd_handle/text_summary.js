import { SlashCommandBuilder } from 'discord.js';

const channel_scb = new SlashCommandBuilder()
channel_scb.setName('text_summary')
  .setDescription('summary text via ai (cringe ik)')
  .addSubcommand(subcommand =>
    subcommand
      .setName('msg_count')
      .setDescription('Message count')
  )
async function execute(interaction) {
  const msg_count = interaction.interaction.getSubcommand() ?? 20;
  const channel = interaction.channel
  const reply = summarize_text(msg_count, channel)
  await interaction.reply(reply)
}

async function summarize_text(msg_count, channel) {
  const messages = await channel.messages.fetch({ limit: msg_count })
  const response = await send_to_ai(messages)
  return response
}

async function send_to_ai(messages) {
  const msg_content = messages
    .map(msg => msg.content)
    .join('\n');

  const prompt = "Summarize the given text below:\n" + msg_content;
  const response = await ai.interactions.create({
    model: 'gemini-3.1-flash-lite',
    input: prompt,
  });


  return response.output_text;
}
export { execute }
