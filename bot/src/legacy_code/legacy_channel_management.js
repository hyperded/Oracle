import fs from 'node:fs/promises'
export const PREREQUISITES_PATH = "../../../data/data.json";
async function save_to_prerequisites(server_id, channel_id)
/*
	server_id and channel_id: server ID and channel ID
*/ {
  let json_data = { servers: {} };
  try {
    let prev_data = await fs.readFile(PREREQUISITES_PATH, 'utf-8');
    json_data = JSON.parse(prev_data);
  }
  catch (readError) {
    if (readError.code !== 'ENOENT') {
      console.log(readError);
      // await msg_source.send("An error occurred while reading prerequisites.");
      return "An error occurred while reading prerequisites.";
    }
  }
  try {

    if (!json_data.servers) {
      json_data.servers = {};
    }

    if (json_data.servers[server_id]) {
      if (json_data.servers[server_id].includes(channel_id)) {
        // await msg_source.send("Channel already added!");
        return "Channel already added!";
      }
      else {
        json_data.servers[server_id].push(channel_id);
      }
    }
    else
    // brand new data
    {
      json_data.servers[server_id] = [channel_id];
    }

    await fs.writeFile(PREREQUISITES_PATH, JSON.stringify(json_data, null, '\t'));
    // await msg_source.send("Channel added!");
    return "Channel added!";
  }
  catch (error) {
    console.log(error);
  }
}

async function remove_from_prerequisites(server_id, channel_id)
/*
	server_id and channel_id: server ID and channel ID
*/ {
  let json_data = { servers: {} };
  try {
    let prev_data = await fs.readFile(PREREQUISITES_PATH, 'utf-8');
    json_data = JSON.parse(prev_data);
  }
  catch (readError) {
    if (readError.code !== 'ENOENT') {
      console.log(readError);
      // await msg_source.send("An error occurred while reading prerequisites.");
      return "An error occurred while reading prerequisites.";
    }
  }
  try {
    if (!json_data.servers) {
      console.log("json_data.servers not found!!");
      return "Internal Error"
    }

    if (json_data.servers[server_id]) {
      if (!json_data.servers[server_id].includes(channel_id)) {
        // await msg_source.send("Channel name does not exist in the \"db\" !");
        return "Channel name does not exist in the \"db\" !";
      }
      else {
        json_data.servers[server_id].splice(json_data.servers[server_id].indexOf(channel_id), 1);
      }
    }
    else
    // server isnt added yet
    {
      // await msg_source.send("Server does not exist in the \"db\" !")
      return "Server does not exist in the \"db\" !";
    }

    await fs.writeFile(PREREQUISITES_PATH, JSON.stringify(json_data, null, '\t'));
    // await msg_source.send("Channel removed!");
    return "Channel removed!"
  }
  catch (error) {
    console.log(error);
  }
}
export async function add_channel_via_msg(msg_source) {
  let server_id = msg_source.guild.id;
  let channel_id = msg_source.id;
  let msg = await save_to_prerequisites(server_id, channel_id);
  msg_source.send(msg)

}

export async function remove_channel_via_msg(msg_source) {
  let server_id = msg_source.guild.id;
  let channel_id = msg_source.id;
  let msg = await remove_from_prerequisites(server_id, channel_id);
  msg_source.send(msg)
}
export async function add_channel_via_msg_with_ids(server_id, channel_id) {
  let msg = await save_to_prerequisites(server_id, channel_id);
  msg_source.send(msg)

}
export async function remove_channel_via_msg_with_ids(server_id, channel_id) {
  let msg = await remove_from_prerequisites(server_id, channel_id);
  msg_source.send(msg)
}

