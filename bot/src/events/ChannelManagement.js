import { SlashCommandBuilder } from 'discord.js';
import { add_channel_via_msg_with_ids, remove_channel_via_msg_with_ids } from '../legacy_code/legacy_channel_management.js'
const channel_scb = new SlashCommandBuilder()
channel_scb.setName('channel')
  .setDescription('Manage channels')
  .addSubcommand(subcommand =>
    subcommand
      .setName('add')
      .setDescription('Add a channel')
      .addChannelOption(option => (
        option.setName("channel-name")
          .setDescription("Select a channel")
          .setRequired(true)
      ))
  )
  .addSubcommand(subcommand =>
    subcommand
      .setName('remove')
      .setDescription('Remove a channel')
      .addChannelOption(option =>
        option
          .setName('channel-name')
          .setDescription('Select a channel')
          .setRequired(true)
      )
  )

async function execute(interaction) {
  const subcommand = interaction.options.getSubcommand();
  const channel = interaction.options.getChannel('channel-name');

  if (subcommand === 'add') {
    await interaction.reply(
      `Adding channel: ${channel.name}`
    );

    add_channel_via_msg_with_ids(
      interaction.guildId,
      channel.id
    );

    console.log(
      `Added channel: ${channel.name} (${channel.id}) for ${interaction.guildId}`
    );
  }

  if (subcommand === 'remove') {
    await interaction.reply(
      `Removing channel: ${channel.name}`
    );

    remove_channel_via_msg_with_ids(
      interaction.guildId,
      channel.id
    );

    console.log(
      `Removed channel: ${channel.name} (${channel.id}) for ${interaction.guildId}`
    );
  }
}
export { execute };
