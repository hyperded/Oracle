import 'dotenv/config'
import fs from 'node:fs/promises'
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
// import { manual_command_handle } from './legacy_code/legacy_manual_command_handle.js'
// import { MCPToolLoop } from '../../agent/src/MCPToolLoop.js'
import { Client, Events, GatewayIntentBits, GuildMessageManager, ChannelType, Partials, SlashCommandBuilder } from 'discord.js'
const token = process.env.DISCORD_TOKEN;
import { channel } from 'node:diagnostics_channel';
import { execute as channel_management } from './events/ChannelManagement.js'
import { execute as text_summary } from './events/text_summary.js';
const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const PREREQUISITES_PATH = join(__dirname, '../../data/data.json');
export const MANUAL_TEXT_COMMANDS = ["add channel", "remove channel"]
const slash_commands = {
  channel_manage: channel_management,
  text_summary: text_summary
}
// Create a new client instance
const client = new Client({
  intents: [GatewayIntentBits.Guilds,
  GatewayIntentBits.GuildMessages,
  GatewayIntentBits.DirectMessages,
  GatewayIntentBits.MessageContent],

  partials: [Partials.Channel, Partials.Message]
});

// Create a folder to save prerequisites.

client.once(Events.ClientReady, async readyClient => {
  console.log(`Ready! Logged in as ${readyClient.user.tag}`);

  // getting prequesites 
  let json_data = { servers: {} };
  try {
    let prev_data = await fs.readFile(PREREQUISITES_PATH, 'utf-8');
    json_data = JSON.parse(prev_data);

  }

  catch (readError) {
    if (readError.code !== 'ENOENT') {
      console.log(readError);
      await msg_source.send("An error occurred while reading prerequisites.");
      console.log("CRITICAL ERROR !!");
      return;
    }
    else {
      await fs.writeFile(PREREQUISITES_PATH, JSON.stringify(json_data, null, 2));
      json_data = JSON.parse(prev_data);
    }
  }

});

// Log in to Discord 
client.login(token);
// client.on("interactionCreate",)
// client.on('messageCreate', manual_command_handle)
client.on("interactionCreate", async interaction => {
  const cmd = slash_commands[interaction.commandName]
  if (cmd) {
    await cmd(interaction)
  }
})
client.on(Events.MessageCreate, async (message) => {
  // CRITICAL: Ignore all bot/webhook messages to prevent self-reply loops
  if (message.author.bot || message.webhookId) return;

  // :f (!message.mentions.has(client.user)) return;

  try {
    await message.channel.sendTyping();

    const res = await fetch('http://127.0.0.1:8000/discord-event', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        channel_id: message.channelId,
        // Note: Discord snowflake IDs exceed JS Number.MAX_SAFE_INTEGER (53-bit).
        // Keep user_id as a string in both JS and Python (str instead of int) to avoid precision loss!
        user_id: message.author.id,
        content: message.content,
      }),
    });

    if (!res.ok) {
      console.error('FastAPI bridge error:', res.status, await res.text());
    }
  } catch (err) {
    console.error('Failed to reach LangGraph server:', err);
  }
});


